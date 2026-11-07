"""Real dependency smoke checks. Durable application acceptance remains future work."""

from uuid import uuid4

import aio_pika
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from ai_task_assistant.adapters.outbound.rabbitmq.topology import (
    FAILED_QUEUE,
    NOTIFICATION_QUEUE,
    TASK_QUEUE,
    declare_topology,
)
from ai_task_assistant.bootstrap.settings import PlatformSettings

pytestmark = pytest.mark.integration


async def test_postgres_connection():
    engine = create_async_engine(PlatformSettings().database_url.get_secret_value())
    try:
        async with engine.connect() as connection:
            assert (await connection.execute(text("SELECT 1"))).scalar_one() == 1
    finally:
        await engine.dispose()


async def test_rabbitmq_topology_and_confirmed_round_trip():
    connection = await aio_pika.connect_robust(
        PlatformSettings().rabbitmq_url.get_secret_value(), timeout=10
    )
    async with connection:
        channel = await connection.channel(publisher_confirms=True, on_return_raises=True)
        await declare_topology(channel)
        for name in (TASK_QUEUE, NOTIFICATION_QUEUE, FAILED_QUEUE):
            await channel.declare_queue(name, passive=True)
        # Use a separate exclusive queue; never inject test jobs into the application queues.
        queue = await channel.declare_queue(exclusive=True, auto_delete=True)
        body = f"smoke-{uuid4()}".encode()
        await channel.default_exchange.publish(
            aio_pika.Message(body=body, delivery_mode=aio_pika.DeliveryMode.PERSISTENT),
            routing_key=queue.name,
            mandatory=True,
            timeout=5,
        )
        delivery = await queue.get(timeout=5)
        assert delivery is not None
        async with delivery.process():
            assert delivery.body == body
