"""Real durable platform checks; test callbacks stand in for Member B workflows."""

from datetime import UTC, datetime
from uuid import uuid4

import pytest

from ai_task_assistant.adapters.outbound.postgres.unit_of_work import PostgresUnitOfWork
from ai_task_assistant.application.outbox.dispatcher import Dispatcher
from ai_task_assistant.contracts.messages import TaskMessage, parse_message
from tests.integration.platform_fixtures import broker, database

pytestmark = pytest.mark.integration


async def test_committed_outbox_reaches_broker_and_is_marked_published(task):
    async with database() as sessions, broker() as rabbit:
        message = TaskMessage(
            message_id=uuid4(),
            correlation_id=task.id,
            created_at=datetime.now(UTC),
            task_id=task.id,
            task_kind=task.kind,
        )
        async with PostgresUnitOfWork(sessions) as uow:
            await uow.tasks.add(task)
            await uow.outbox.add(message, available_at=datetime.now(UTC))
            await uow.commit()
        dispatcher = Dispatcher(lambda: PostgresUnitOfWork(sessions), rabbit.publisher)
        report = await dispatcher.dispatch_once()
        assert report.published == 1
        async with PostgresUnitOfWork(sessions) as uow:
            assert await uow.outbox.pending_count() == 0
        queue = await rabbit.channel.get_queue(rabbit.topology.task_queue)
        delivery = await queue.get(timeout=5)
        assert parse_message(delivery.body) == message
        await delivery.ack()


async def test_expired_worker_is_retried_then_failed_with_a_fenced_old_token(task):
    from datetime import timedelta

    from ai_task_assistant.application.outbox.recovery import LeaseRecovery
    from ai_task_assistant.domain.errors import StaleLease
    from ai_task_assistant.domain.tasks import TaskStatus

    async with database() as sessions:

        def factory():
            return PostgresUnitOfWork(sessions)

        async with factory() as uow:
            await uow.tasks.add(task)
            first = await uow.tasks.claim(
                task.id, generation=0, now=task.created_at, lease_seconds=1, max_attempts=2
            )
            await uow.commit()
        now = task.created_at + timedelta(seconds=2)
        recovery = LeaseRecovery(factory, clock=lambda: now, retry_seconds=0)
        assert (await recovery.recover_once()).tasks_retried == 1
        async with factory() as uow:
            recovered = await uow.tasks.get(task.id)
            assert recovered.status == TaskStatus.RETRY_SCHEDULED
            assert recovered.dispatch_generation == 1
            old_result = first.complete(
                token=first.lease_token, result_text="stale", now=task.created_at
            )
            with pytest.raises(StaleLease):
                await uow.tasks.save_claimed(old_result, token=first.lease_token, now=now)
        async with factory() as uow:
            second = await uow.tasks.claim(
                task.id, generation=1, now=now, lease_seconds=1, max_attempts=99
            )
            assert second.attempt_count == 2
            await uow.commit()
        now += timedelta(seconds=2)
        assert (await recovery.recover_once()).tasks_failed == 1
        async with factory() as uow:
            failed = await uow.tasks.get(task.id)
            assert failed.status == TaskStatus.FAILED
            assert failed.error_code == "processing_lease_expired"
            assert (await uow.notifications.for_task(task.id))[0].text
            assert len(await uow.tasks.attempts(task.id)) == 2
