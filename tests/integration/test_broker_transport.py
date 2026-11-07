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


async def test_unroutable_publication_is_not_reported_as_success():
    from tests.integration.platform_fixtures import broker

    async with broker() as rabbit:
        queue = await rabbit.channel.get_queue(rabbit.topology.task_queue)
        await queue.unbind(rabbit.topology.task_exchange, routing_key="task.ask.v1")
        message = TaskMessage(
            message_id=uuid4(),
            correlation_id=uuid4(),
            task_id=uuid4(),
            task_kind=TaskKind.ASK,
            created_at=datetime.now(UTC),
        )
        with pytest.raises(aio_pika.exceptions.DeliveryError):
            await rabbit.publisher.publish(message)
        assert await queue.get(fail=False) is None


async def test_callback_failure_requeues_instead_of_acknowledging():
    from ai_task_assistant.adapters.outbound.rabbitmq.consumer import RabbitConsumer
    from ai_task_assistant.application.ports.delivery import DeliveryDecision
    from tests.integration.platform_fixtures import broker

    async with broker() as rabbit:
        channel = await rabbit.consumer_channel()
        queue = await channel.get_queue(rabbit.topology.task_queue)
        message = TaskMessage(
            message_id=uuid4(),
            correlation_id=uuid4(),
            task_id=uuid4(),
            task_kind=TaskKind.ASK,
            created_at=datetime.now(UTC),
        )
        await rabbit.publisher.publish(message)
        consumer = RabbitConsumer(channel, queue_name=queue.name, message_type=TaskMessage)

        async def interrupted(message):
            raise RuntimeError("transaction did not commit")

        with pytest.raises(RuntimeError):
            await consumer.handle(await queue.get(timeout=5), interrupted)
        redelivery = await queue.get(timeout=5)
        assert redelivery.redelivered

        async def committed(message):
            return DeliveryDecision.COMMITTED

        await consumer.handle(redelivery, committed)
        assert await queue.get(fail=False) is None


async def test_unacknowledged_channel_loss_redelivers_to_another_consumer():
    from tests.integration.platform_fixtures import broker

    async with broker() as rabbit:
        message = TaskMessage(
            message_id=uuid4(),
            correlation_id=uuid4(),
            task_id=uuid4(),
            task_kind=TaskKind.ASK,
            created_at=datetime.now(UTC),
        )
        await rabbit.publisher.publish(message)
        first_channel = await rabbit.consumer_channel()
        queue = await first_channel.get_queue(rabbit.topology.task_queue)
        first = await queue.get(timeout=5)
        await first_channel.close()
        second_channel = await rabbit.consumer_channel()
        second_queue = await second_channel.get_queue(rabbit.topology.task_queue)
        second = await second_queue.get(timeout=5)
        assert second.redelivered
        assert parse_message(second.body) == parse_message(first.body)
        await second.ack()


async def test_failed_inspection_returns_metadata_and_requeues_without_replay():
    from ai_task_assistant.entrypoints.platform import inspect_failed
    from tests.integration.platform_fixtures import broker

    async with broker() as rabbit:
        exchange = await rabbit.channel.get_exchange(rabbit.topology.failed_exchange)
        await exchange.publish(aio_pika.Message(body=b"private-payload"), routing_key="invalid")
        summaries = await inspect_failed(rabbit.channel, limit=1, topology=rabbit.topology)
        assert summaries == [{"size_bytes": 15, "valid_envelope": False}]
        queue = await rabbit.channel.get_queue(rabbit.topology.failed_queue)
        delivery = await queue.get(timeout=5)
        assert delivery.body == b"private-payload"
        await delivery.ack()
        work_queue = await rabbit.channel.get_queue(rabbit.topology.task_queue)
        assert await work_queue.get(fail=False) is None
