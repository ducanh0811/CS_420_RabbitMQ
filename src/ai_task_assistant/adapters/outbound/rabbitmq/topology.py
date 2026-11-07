"""Declare the agreed durable topology without consuming or purging any messages."""

import asyncio

import aio_pika
from aio_pika.abc import AbstractChannel

TASK_EXCHANGE = "assistant.tasks"
NOTIFICATION_EXCHANGE = "assistant.notifications"
FAILED_EXCHANGE = "assistant.failed"
TASK_QUEUE = "ai.text.q"
NOTIFICATION_QUEUE = "telegram.send.q"
FAILED_QUEUE = "assistant.failed.q"


async def declare_topology(channel: AbstractChannel) -> None:
    failed = await channel.declare_exchange(
        FAILED_EXCHANGE, aio_pika.ExchangeType.TOPIC, durable=True
    )
    tasks = await channel.declare_exchange(TASK_EXCHANGE, aio_pika.ExchangeType.TOPIC, durable=True)
    notifications = await channel.declare_exchange(
        NOTIFICATION_EXCHANGE, aio_pika.ExchangeType.DIRECT, durable=True
    )
    failed_queue = await channel.declare_queue(FAILED_QUEUE, durable=True)
    await failed_queue.bind(failed, routing_key="#")
    dlx = {"x-dead-letter-exchange": FAILED_EXCHANGE}
    task_queue = await channel.declare_queue(TASK_QUEUE, durable=True, arguments=dlx)
    for key in ("task.ask.v1", "task.summarize.v1"):
        await task_queue.bind(tasks, routing_key=key)
    notification_queue = await channel.declare_queue(
        NOTIFICATION_QUEUE, durable=True, arguments=dlx
    )
    await notification_queue.bind(notifications, routing_key="telegram.send.v1")


async def _run() -> None:
    from ai_task_assistant.bootstrap.settings import Settings

    settings = Settings()
    connection = await aio_pika.connect_robust(settings.rabbitmq_url.get_secret_value())
    async with connection:
        channel = await connection.channel(publisher_confirms=True, on_return_raises=True)
        await declare_topology(channel)
    print("RabbitMQ topology declared.")


if __name__ == "__main__":
    asyncio.run(_run())
