"""Declare the agreed durable topology without consuming or purging any messages."""

import asyncio
import re
from dataclasses import dataclass

import aio_pika
from aio_pika.abc import AbstractChannel

TASK_EXCHANGE = "assistant.tasks"
NOTIFICATION_EXCHANGE = "assistant.notifications"
FAILED_EXCHANGE = "assistant.failed"
TASK_QUEUE = "ai.text.q"
ORDER_QUEUE = "service.order.q"
PAYMENT_QUEUE = "service.payment.q"
WARRANTY_QUEUE = "service.warranty.q"
NOTIFICATION_QUEUE = "telegram.send.q"
FAILED_QUEUE = "assistant.failed.q"


@dataclass(frozen=True, slots=True)
class Topology:
    """Default v1 names are unchanged; test namespaces isolate live checks."""

    prefix: str = ""

    def __post_init__(self):
        if len(self.prefix) > 80 or not re.fullmatch(r"[A-Za-z0-9_.-]*", self.prefix):
            raise ValueError("Invalid broker namespace")

    @property
    def task_exchange(self):
        return self.prefix + TASK_EXCHANGE

    @property
    def notification_exchange(self):
        return self.prefix + NOTIFICATION_EXCHANGE

    @property
    def failed_exchange(self):
        return self.prefix + FAILED_EXCHANGE

    @property
    def task_queue(self):
        return self.prefix + TASK_QUEUE

    @property
    def order_queue(self):
        return self.prefix + ORDER_QUEUE

    @property
    def payment_queue(self):
        return self.prefix + PAYMENT_QUEUE

    @property
    def warranty_queue(self):
        return self.prefix + WARRANTY_QUEUE

    @property
    def notification_queue(self):
        return self.prefix + NOTIFICATION_QUEUE

    @property
    def failed_queue(self):
        return self.prefix + FAILED_QUEUE

    @property
    def task_queues(self):
        return (
            self.task_queue,
            self.order_queue,
            self.payment_queue,
            self.warranty_queue,
        )

    @property
    def queues(self):
        return (
            self.task_queue,
            self.order_queue,
            self.payment_queue,
            self.warranty_queue,
            self.notification_queue,
            self.failed_queue,
        )

    @property
    def exchanges(self):
        return self.task_exchange, self.notification_exchange, self.failed_exchange


async def declare_topology(channel: AbstractChannel, *, topology: Topology | None = None) -> None:
    topology = topology or Topology()
    failed = await channel.declare_exchange(
        topology.failed_exchange, aio_pika.ExchangeType.TOPIC, durable=True
    )
    tasks = await channel.declare_exchange(
        topology.task_exchange, aio_pika.ExchangeType.TOPIC, durable=True
    )
    notifications = await channel.declare_exchange(
        topology.notification_exchange, aio_pika.ExchangeType.DIRECT, durable=True
    )
    failed_queue = await channel.declare_queue(topology.failed_queue, durable=True)
    await failed_queue.bind(failed, routing_key="#")
    # Retain the original v1 queue arguments; changing them needs a broker migration.
    dlx = {"x-dead-letter-exchange": topology.failed_exchange}
    task_queue = await channel.declare_queue(topology.task_queue, durable=True, arguments=dlx)
    for key in ("task.ask.v1", "task.summarize.v1", "task.news.v1"):
        await task_queue.bind(tasks, routing_key=key)
    for queue_name, routing_key in (
        (topology.order_queue, "task.order.v1"),
        (topology.payment_queue, "task.payment.v1"),
        (topology.warranty_queue, "task.warranty.v1"),
    ):
        queue = await channel.declare_queue(queue_name, durable=True, arguments=dlx)
        await queue.bind(tasks, routing_key=routing_key)
    notification_queue = await channel.declare_queue(
        topology.notification_queue, durable=True, arguments=dlx
    )
    await notification_queue.bind(notifications, routing_key="telegram.send.v1")


async def _run() -> None:
    from ai_task_assistant.bootstrap.settings import PlatformSettings

    settings = PlatformSettings()
    connection = await aio_pika.connect_robust(settings.rabbitmq_url.get_secret_value())
    async with connection:
        channel = await connection.channel(publisher_confirms=True, on_return_raises=True)
        await declare_topology(channel)
    print("RabbitMQ topology declared.")


if __name__ == "__main__":
    asyncio.run(_run())
