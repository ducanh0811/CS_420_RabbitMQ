"""Delivery state is independent of computation state."""

from dataclasses import dataclass
from enum import StrEnum
from uuid import UUID


class NotificationStatus(StrEnum):
    PENDING = "pending"
    SENDING = "sending"
    RETRY_SCHEDULED = "retry_scheduled"
    DELIVERED = "delivered"
    FAILED = "failed"


@dataclass(frozen=True, slots=True)
class Notification:
    id: UUID
    task_id: UUID | None
    chat_id: int
    text: str
    ordinal: int
    status: NotificationStatus = NotificationStatus.PENDING
    dispatch_generation: int = 0
    attempt_count: int = 0
    lease_token: UUID | None = None

    def __post_init__(self) -> None:
        if not self.text.strip():
            raise ValueError("Notification requires text")
        if min(self.ordinal, self.dispatch_generation, self.attempt_count) < 0:
            raise ValueError("Notification counters cannot be negative")
