"""Reference-only, mandatory, positively confirmed publications."""

import aio_pika
from aio_pika.abc import AbstractChannel

from ai_task_assistant.adapters.outbound.rabbitmq.topology import Topology
from ai_task_assistant.contracts.messages import BrokerMessage, FailureMessage, NotificationMessage


class PublicationError(RuntimeError):
    """Publication was not positively confirmed; keep the outbox record pending."""


class RabbitPublisher:
    def __init__(
        self, channel: AbstractChannel, *, topology: Topology | None = None, timeout: float = 5
    ):
        if not channel.publisher_confirms or not channel.on_return_raises:
            raise ValueError("Publisher requires confirms and on_return_raises")
        if timeout <= 0:
            raise ValueError("Publication timeout must be positive")
        self.channel, self.topology, self.timeout = channel, topology or Topology(), timeout

    async def publish(self, message: BrokerMessage) -> None:
        exchange_name = self.topology.task_exchange
        if isinstance(message, NotificationMessage):
            exchange_name = self.topology.notification_exchange
        elif isinstance(message, FailureMessage):
            exchange_name = self.topology.failed_exchange
        exchange = await self.channel.get_exchange(exchange_name, ensure=False)
        confirmation = await exchange.publish(
            aio_pika.Message(
                body=message.model_dump_json().encode(),
                content_type="application/json",
                type=message.event_type,
                message_id=str(message.message_id),
                correlation_id=str(message.correlation_id),
                timestamp=message.created_at,
                delivery_mode=aio_pika.DeliveryMode.PERSISTENT,
            ),
            routing_key=message.routing_key,
            mandatory=True,
            timeout=self.timeout,
        )
        if getattr(confirmation, "name", None) != "Basic.Ack":
            raise PublicationError("Broker did not positively confirm publication")
