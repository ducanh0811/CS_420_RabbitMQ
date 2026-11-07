"""Own robust connection lifetime and keep publisher and consumer channels separate."""

import aio_pika

from ai_task_assistant.adapters.outbound.rabbitmq.publisher import RabbitPublisher
from ai_task_assistant.adapters.outbound.rabbitmq.topology import Topology, declare_topology


class RabbitBroker:
    def __init__(self, url: str, *, topology: Topology | None = None, timeout: float = 10):
        self._url, self.topology, self.timeout = url, topology or Topology(), timeout

    async def __aenter__(self):
        self.connection = await aio_pika.connect_robust(self._url, timeout=self.timeout)
        try:
            self.channel = await self.connection.channel(
                publisher_confirms=True, on_return_raises=True
            )
            await declare_topology(self.channel, topology=self.topology)
            self.publisher = RabbitPublisher(self.channel, topology=self.topology)
        except BaseException:
            await self.connection.close()
            raise
        return self

    async def consumer_channel(self, *, prefetch: int = 1):
        if prefetch <= 0:
            raise ValueError("Prefetch must be positive")
        channel = await self.connection.channel()
        await channel.set_qos(prefetch_count=prefetch)
        return channel

    async def __aexit__(self, *args):
        await self.connection.close()
