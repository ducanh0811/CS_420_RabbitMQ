"""Delivery state is independent of computation state."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from enum import StrEnum
from uuid import UUID, uuid4

from ai_task_assistant.domain.errors import InvalidTransition, StaleLease
from ai_task_assistant.domain.tasks import require_aware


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
    lease_until: datetime | None = None
    attempt_limit: int | None = None

    def __post_init__(self) -> None:
        if not self.text.strip():
            raise ValueError("Notification requires text")
        if min(self.ordinal, self.dispatch_generation, self.attempt_count) < 0:
            raise ValueError("Notification counters cannot be negative")
        if self.attempt_limit is not None and self.attempt_limit <= 0:
            raise ValueError("Saved attempt limit must be positive")

        if self.lease_until is not None:
            require_aware(self.lease_until)
        if self.status == NotificationStatus.SENDING:
            if self.lease_token is None or self.lease_until is None:
                raise ValueError("Sending requires a token and deadline")
        elif self.lease_token is not None or self.lease_until is not None:
            raise ValueError("Only sending notifications hold leases")

    def claim(
        self, *, generation: int, now: datetime, lease_seconds: int, max_attempts: int
    ) -> Notification:
        require_aware(now)
        if lease_seconds <= 0 or max_attempts <= 0:
            raise ValueError("Lease and attempt budget must be positive")
        if generation != self.dispatch_generation:
            raise StaleLease("Notification generation is stale")
        if self.status not in (
            NotificationStatus.PENDING,
            NotificationStatus.RETRY_SCHEDULED,
        ) or self.attempt_count >= (self.attempt_limit or max_attempts):
            raise InvalidTransition("Notification is active, terminal, or exhausted")
        return replace(
            self,
            status=NotificationStatus.SENDING,
            attempt_count=self.attempt_count + 1,
            attempt_limit=self.attempt_limit or max_attempts,
            lease_token=uuid4(),
            lease_until=now + timedelta(seconds=lease_seconds),
        )

    def _check_lease(self, token: UUID, now: datetime) -> None:
        require_aware(now)
        if (
            self.status != NotificationStatus.SENDING
            or self.lease_token != token
            or self.lease_until is None
            or self.lease_until <= now
        ):
            raise StaleLease("Notification lease is absent, expired, or replaced")

    def deliver(self, *, token: UUID, now: datetime) -> Notification:
        self._check_lease(token, now)
        return replace(
            self, status=NotificationStatus.DELIVERED, lease_token=None, lease_until=None
        )

    def fail(self, *, token: UUID, now: datetime) -> Notification:
        self._check_lease(token, now)
        return replace(self, status=NotificationStatus.FAILED, lease_token=None, lease_until=None)

    def schedule_retry(self, *, token: UUID, now: datetime, max_attempts: int) -> Notification:
        self._check_lease(token, now)
        if self.attempt_count >= (self.attempt_limit or max_attempts):
            raise InvalidTransition("Notification attempt budget exhausted")
        return replace(
            self,
            status=NotificationStatus.RETRY_SCHEDULED,
            dispatch_generation=self.dispatch_generation + 1,
            lease_token=None,
            lease_until=None,
        )
