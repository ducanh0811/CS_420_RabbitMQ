"""Consumer callbacks report durable completion, or ask transport to retry later."""

from enum import StrEnum
from typing import Protocol

from ai_task_assistant.contracts.messages import BrokerMessage


class DeliveryDecision(StrEnum):
    COMMITTED = "committed"
    RETRY_LATER = "retry_later"


class DeliveryHandler(Protocol):
    async def __call__(self, message: BrokerMessage) -> DeliveryDecision:
        """Return COMMITTED only after durable next state (or terminal duplicate) exists.

        A normal Python return is not sufficient for acknowledgement. RETRY_LATER
        requeues with transport backoff; business retries should commit an outbox
        intent and return COMMITTED instead.
        """
        ...
