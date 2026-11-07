"""Explicit opt-in faults against this project's local Compose dependencies only.

These tests temporarily stop services. Ordinary CI/service checks never run them.
"""

import asyncio
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

import aio_pika
import pytest
from sqlalchemy.exc import SQLAlchemyError

from ai_task_assistant.adapters.outbound.postgres.unit_of_work import PostgresUnitOfWork
from ai_task_assistant.adapters.outbound.rabbitmq.connection import RabbitBroker
from ai_task_assistant.adapters.outbound.rabbitmq.publisher import RabbitPublisher
from ai_task_assistant.adapters.outbound.rabbitmq.topology import Topology, declare_topology
from ai_task_assistant.application.outbox.dispatcher import Dispatcher
from ai_task_assistant.bootstrap.settings import PlatformSettings
from ai_task_assistant.contracts.messages import TaskMessage, parse_message
from tests.integration.platform_fixtures import database

pytestmark = pytest.mark.integration
ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(autouse=True)
def require_explicit_local_fault_opt_in(request):
    if not request.config.getoption("--run-fault-injection"):
        pytest.skip("Pass --run-integration --run-fault-injection to stop local Compose services")
    settings = PlatformSettings()
    for url, port in [
        (settings.database_url.get_secret_value(), 5432),
        (settings.rabbitmq_url.get_secret_value(), 5672),
    ]:
        parsed = urlsplit(url)
        if parsed.hostname not in {"localhost", "127.0.0.1", "::1"} or parsed.port != port:
            pytest.fail("Fault checks require the default local Compose endpoints")


async def compose(*arguments):
    result = await asyncio.to_thread(
        subprocess.run,
        ["docker", "compose", *arguments],
        cwd=ROOT,
        capture_output=True,
        timeout=60,
        check=False,
    )
    if result.returncode:
        raise RuntimeError("Local Compose operation failed: " + " ".join(arguments))
    return result.stdout.decode()


async def test_postgres_shutdown_rolls_back_uncommitted_admission(task):
    async with database() as sessions:
        stopped = False
        try:
            with pytest.raises(SQLAlchemyError):
                async with PostgresUnitOfWork(sessions) as uow:
                    await uow.tasks.add(task)
                    await uow.updates.add(bot_id=11, update_id=12, task_id=task.id)
                    await uow.outbox.add(
                        TaskMessage(
                            message_id=uuid4(),
                            correlation_id=task.id,
                            created_at=datetime.now(UTC),
                            task_id=task.id,
                            task_kind=task.kind,
                        ),
                        available_at=datetime.now(UTC),
                    )
                    stopped = True
                    await compose("stop", "--timeout", "3", "postgres")
                    await uow.commit()
        finally:
            if stopped:
                await compose("up", "-d", "--wait", "postgres")
        async with PostgresUnitOfWork(sessions) as uow:
            assert await uow.tasks.get(task.id) is None
            assert not await uow.updates.contains(bot_id=11, update_id=12)
            assert await uow.outbox.pending_count() == 0


async def test_rabbitmq_shutdown_preserves_committed_outbox_for_recovery(task):
    settings = PlatformSettings()
    topology = Topology(prefix="test_" + uuid4().hex + ".")

    class ConnectingPublisher:
        async def publish(self, message):
            connection = await aio_pika.connect(settings.rabbitmq_url.get_secret_value(), timeout=5)
            async with connection:
                channel = await connection.channel(publisher_confirms=True, on_return_raises=True)
                await declare_topology(channel, topology=topology)
                await RabbitPublisher(channel, topology=topology).publish(message)

    async with database() as sessions:
        current = datetime.now(UTC)
        message = TaskMessage(
            message_id=uuid4(),
            correlation_id=task.id,
            created_at=current,
            task_id=task.id,
            task_kind=task.kind,
        )
        async with PostgresUnitOfWork(sessions) as uow:
            await uow.tasks.add(task)
            await uow.outbox.add(message, available_at=current)
            await uow.commit()
        dispatcher = Dispatcher(
            lambda: PostgresUnitOfWork(sessions), ConnectingPublisher(), clock=lambda: current
        )
        stopped = False
        try:
            stopped = True
            await compose("stop", "--timeout", "3", "rabbitmq")
            assert (await dispatcher.dispatch_once()).failed == 1
            async with PostgresUnitOfWork(sessions) as uow:
                assert await uow.outbox.pending_count() == 1
        finally:
            if stopped:
                await compose("up", "-d", "--wait", "rabbitmq")
        current += timedelta(seconds=5)
        report = await dispatcher.dispatch_once()
        assert report.published == 1, report.error_type
        async with RabbitBroker(
            settings.rabbitmq_url.get_secret_value(), topology=topology
        ) as rabbit:
            try:
                queue = await rabbit.channel.get_queue(topology.task_queue)
                delivery = await queue.get(timeout=5)
                assert parse_message(delivery.body).message_id == message.message_id
                await delivery.ack()
            finally:
                for name in topology.queues:
                    await rabbit.channel.queue_delete(name)
                for name in topology.exchanges:
                    await rabbit.channel.exchange_delete(name)
