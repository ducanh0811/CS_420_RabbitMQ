"""Immutable task snapshots. Repositories must enforce transitions atomically in storage."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from uuid import UUID, uuid4

from ai_task_assistant.domain.errors import InvalidTransition, StaleLease


class TaskKind(StrEnum):
    ASK = "ask"
    SUMMARIZE = "summarize"
    NEWS = "news"
    ORDER = "order"
    PAYMENT = "payment"
    WARRANTY = "warranty"


class TaskStatus(StrEnum):
    QUEUED = "queued"
    PROCESSING = "processing"
    RETRY_SCHEDULED = "retry_scheduled"
    COMPLETED = "completed"
    FAILED = "failed"


def require_aware(value: datetime) -> None:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("Use a timezone-aware datetime")


@dataclass(frozen=True, slots=True)
class Task:
    id: UUID
    user_id: int
    chat_id: int
    kind: TaskKind
    input_text: str
    created_at: datetime
    model_id: str = "fake-v1"
    prompt_version: str = "v1"
    status: TaskStatus = TaskStatus.QUEUED
    dispatch_generation: int = 0
    attempt_count: int = 0
    lease_token: UUID | None = None
    lease_until: datetime | None = None
    result_text: str | None = None
    error_code: str | None = None
    attempt_limit: int | None = None

    def __post_init__(self) -> None:
        require_aware(self.created_at)
        if not self.input_text.strip():
            raise ValueError("Task input must contain text")
        if self.attempt_count < 0 or self.dispatch_generation < 0:
            raise ValueError("Attempt count and generation cannot be negative")
        if self.attempt_limit is not None and self.attempt_limit <= 0:
            raise ValueError("Saved attempt limit must be positive")
        if self.lease_until is not None:
            require_aware(self.lease_until)
        if self.status == TaskStatus.PROCESSING:
            if self.lease_token is None or self.lease_until is None:
                raise ValueError("Processing requires a token and lease deadline")
        elif self.lease_token is not None or self.lease_until is not None:
            raise ValueError("Only processing tasks may hold a lease")
        if self.status == TaskStatus.COMPLETED and not self.result_text:
            raise ValueError("Completed tasks require a saved result")

    @classmethod
    def create(cls, *, user_id: int, chat_id: int, kind: TaskKind, input_text: str) -> Task:
        return cls(
            id=uuid4(),
            user_id=user_id,
            chat_id=chat_id,
            kind=kind,
            input_text=input_text,
            created_at=datetime.now(UTC),
        )

    def belongs_to(self, *, user_id: int, chat_id: int) -> bool:
        return self.user_id == user_id and self.chat_id == chat_id

    def claim(
        self, *, generation: int, now: datetime, lease_seconds: int, max_attempts: int
    ) -> Task:
        require_aware(now)
        if lease_seconds <= 0 or max_attempts <= 0:
            raise ValueError("Lease duration and attempt budget must be positive")
        if self.status not in (TaskStatus.QUEUED, TaskStatus.RETRY_SCHEDULED):
            raise InvalidTransition("Only queued or retry-scheduled tasks can be claimed")
        if generation != self.dispatch_generation:
            raise StaleLease("Delivery generation is stale")
        budget = self.attempt_limit or max_attempts
        if self.attempt_count >= budget:
            raise InvalidTransition("Attempt budget exhausted")
        return replace(
            self,
            status=TaskStatus.PROCESSING,
            attempt_count=self.attempt_count + 1,
            attempt_limit=budget,
            lease_token=uuid4(),
            lease_until=now + timedelta(seconds=lease_seconds),
        )

    def _check_lease(self, token: UUID, now: datetime) -> None:
        require_aware(now)
        if (
            self.status != TaskStatus.PROCESSING
            or token != self.lease_token
            or self.lease_until is None
            or now >= self.lease_until
        ):
            raise StaleLease("Processing lease is absent, expired, or replaced")

    def complete(self, *, token: UUID, result_text: str, now: datetime) -> Task:
        self._check_lease(token, now)
        if not result_text.strip():
            raise ValueError("A completed task requires nonempty output")
        return replace(
            self,
            status=TaskStatus.COMPLETED,
            result_text=result_text,
            error_code=None,
            lease_token=None,
            lease_until=None,
        )

    def fail(self, *, token: UUID, error_code: str, now: datetime) -> Task:
        self._check_lease(token, now)
        if not error_code.strip():
            raise ValueError("A failure requires a sanitized error code")
        return replace(
            self,
            status=TaskStatus.FAILED,
            error_code=error_code,
            lease_token=None,
            lease_until=None,
        )

    def schedule_retry(self, *, token: UUID, now: datetime, max_attempts: int) -> Task:
        self._check_lease(token, now)
        if self.attempt_count >= (self.attempt_limit or max_attempts):
            raise InvalidTransition("Attempt budget exhausted; record failure instead")
        return replace(
            self,
            status=TaskStatus.RETRY_SCHEDULED,
            dispatch_generation=self.dispatch_generation + 1,
            lease_token=None,
            lease_until=None,
        )
