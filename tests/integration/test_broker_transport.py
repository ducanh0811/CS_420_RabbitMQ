"""Transport behavior on isolated RabbitMQ queues, not application queue contents."""

from datetime import UTC, datetime
from uuid import uuid4

import aio_pika
import pytest

from ai_task_assistant.adapters.outbound.rabbitmq.publisher import RabbitPublisher
from ai_task_assistant.adapters.outbound.rabbitmq.topology import Topology, declare_topology
from ai_task_assistant.bootstrap.settings import PlatformSettings
from ai_task_assistant.contracts.messages import TaskMessage, parse_message
from ai_task_assistant.domain.tasks import TaskKind

pytestmark = pytest.mark.integration


async def test_confirmed_reference_message_reaches_its_queue():
    topology = Topology(prefix="test_" + uuid4().hex + ".")
    connection = await aio_pika.connect_robust(
        PlatformSettings().rabbitmq_url.get_secret_value(), timeout=10
    )
    async with connection:
        channel = await connection.channel(publisher_confirms=True, on_return_raises=True)
        await declare_topology(channel, topology=topology)
        try:
            publisher = RabbitPublisher(channel, topology=topology)
            message = TaskMessage(
                message_id=uuid4(),
                correlation_id=uuid4(),
                task_id=uuid4(),
                task_kind=TaskKind.ASK,
                created_at=datetime.now(UTC),
            )
            await publisher.publish(message)
            queue = await channel.get_queue(topology.task_queue)
            delivery = await queue.get(timeout=5)
            assert parse_message(delivery.body) == message
            assert delivery.message_id == str(message.message_id)
            assert delivery.delivery_mode == aio_pika.DeliveryMode.PERSISTENT
            await delivery.ack()
        finally:
            for name in topology.queues:
                await channel.queue_delete(name)
            for name in topology.exchanges:
                await channel.exchange_delete(name)


async def test_invalid_delivery_is_dead_lettered_without_running_application():
    from ai_task_assistant.adapters.outbound.rabbitmq.consumer import RabbitConsumer
    from tests.integration.platform_fixtures import broker

    async with broker() as rabbit:
        channel = await rabbit.consumer_channel()
        queue = await channel.get_queue(rabbit.topology.task_queue)
        await rabbit.channel.default_exchange.publish(
            aio_pika.Message(body=b"not-json"), routing_key=queue.name
        )
        delivery = await queue.get(timeout=5)

        async def application(message):
            pytest.fail("Invalid payload reached application")

        await RabbitConsumer(channel, queue_name=queue.name, message_type=TaskMessage).handle(
            delivery, application
        )
        failed = await channel.get_queue(rabbit.topology.failed_queue)
        dead = await failed.get(timeout=5)
        assert dead.body == b"not-json"
        await dead.ack()
