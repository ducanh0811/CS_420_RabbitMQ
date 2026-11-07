"""Initial shared storage seam, not a claim that durable adapters already exist.

All mutating methods run in the caller's transaction and never commit on their own.
Member A implements SQL adapters; Member B implements callers. Extend this seam
jointly for attempt records, chunk claims, lease recovery and rate-gate operations.
"""

from datetime import datetime
from types import TracebackType
from typing import Protocol, Self
from uuid import UUID

from ai_task_assistant.contracts.messages import BrokerMessage
from ai_task_assistant.domain.notifications import Notification
from ai_task_assistant.domain.tasks import Task


class TaskRepository(Protocol):
    async def add(self, task: Task) -> None: ...

    async def get_owned(self, task_id: UUID, *, user_id: int, chat_id: int) -> Task | None: ...

    async def history(self, *, user_id: int, chat_id: int, limit: int = 10) -> list[Task]: ...

    async def claim(
        self,
        task_id: UUID,
        *,
        generation: int,
        now: datetime,
        lease_seconds: int,
        max_attempts: int,
    ) -> Task | None:
        """Atomically claim a due generation. Return None for active/stale/terminal work."""
        ...

    async def save_claimed(self, task: Task, *, token: UUID, now: datetime) -> None:
        """Conditional write against stored token and expiry; raise StaleLease on failure."""
        ...


class ProcessedUpdateRepository(Protocol):
    async def find(self, *, bot_id: int, update_id: int) -> UUID | None: ...

    async def add(self, *, bot_id: int, update_id: int, task_id: UUID) -> None:
        """Unique bot_id/update_id. Concurrent admission must resolve to the original task."""
        ...


class OutboxRepository(Protocol):
    async def add(self, message: BrokerMessage, *, available_at: datetime) -> None: ...


class NotificationRepository(Protocol):
    async def add(self, notification: Notification) -> None: ...

    async def for_task(self, task_id: UUID) -> list[Notification]: ...


class UnitOfWork(Protocol):
    tasks: TaskRepository
    updates: ProcessedUpdateRepository
    outbox: OutboxRepository
    notifications: NotificationRepository

    async def __aenter__(self) -> Self: ...

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        """Rollback unless explicitly committed, including on an exception."""
        ...

    async def commit(self) -> None: ...

    async def rollback(self) -> None: ...
