"""Manual-ack transport; malformed deliveries never enter application code."""

import asyncio
import logging

from aio_pika.abc import AbstractChannel, AbstractIncomingMessage
from pydantic import ValidationError

from ai_task_assistant.application.ports.delivery import DeliveryDecision, DeliveryHandler
from ai_task_assistant.contracts.messages import NotificationMessage, TaskMessage, parse_message

logger = logging.getLogger(__name__)


class RetryDelivery(RuntimeError):
    pass


class RabbitConsumer:
    def __init__(
        self,
        channel: AbstractChannel,
        *,
        queue_name: str,
        message_type: type[TaskMessage] | type[NotificationMessage],
        failure_backoff: float = 1,
    ):
        if failure_backoff <= 0:
            raise ValueError("Consumer backoff must be positive")
        self.channel, self.queue_name, self.message_type = channel, queue_name, message_type
        self.failure_backoff = failure_backoff

    async def handle(self, delivery: AbstractIncomingMessage, handler: DeliveryHandler) -> None:
        # process() rejects on callback failure/cancellation and acknowledges only
        # after the explicit durable completion decision below.
        async with delivery.process(requeue=True, ignore_processed=True):
            try:
                message = parse_message(delivery.body)
            except ValidationError:
                await delivery.reject(requeue=False)
                logger.warning(
                    "broker_payload_rejected", extra={"event": "broker_payload_rejected"}
                )
                return
            if (
                not isinstance(message, self.message_type)
                or delivery.routing_key != message.routing_key
            ):
                await delivery.reject(requeue=False)
                return
            decision = await handler(message)
            if decision is not DeliveryDecision.COMMITTED:
                raise RetryDelivery("Handler has not committed a durable outcome")

    async def run(self, handler: DeliveryHandler, *, stop: asyncio.Event) -> None:
        queue = await self.channel.get_queue(self.queue_name)

        async def consume():
            async with queue.iterator() as deliveries:
                async for delivery in deliveries:
                    if stop.is_set():
                        return
                    try:
                        await self.handle(delivery, handler)
                    except Exception as error:
                        logger.warning(
                            "broker_handler_retry",
                            extra={
                                "event": "broker_handler_retry",
                                "error_type": type(error).__name__,
                            },
                        )
                        try:
                            await asyncio.wait_for(stop.wait(), timeout=self.failure_backoff)
                        except TimeoutError:
                            pass

        task = asyncio.create_task(consume())
        stopped = asyncio.create_task(stop.wait())
        try:
            done, _ = await asyncio.wait((task, stopped), return_when=asyncio.FIRST_COMPLETED)
            if task in done:
                await task
        finally:
            task.cancel()
            stopped.cancel()
            await asyncio.gather(task, stopped, return_exceptions=True)
