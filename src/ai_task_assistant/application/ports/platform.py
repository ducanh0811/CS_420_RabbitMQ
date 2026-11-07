"""Additive Member A persistence contracts; existing v1 storage methods remain valid.

A unit of work is single-use and repositories never commit independently.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol
from uuid import UUID

from ai_task_assistant.application.ports.storage import (
    NotificationRepository,
    ProcessedUpdateRepository,
    TaskRepository,
    UnitOfWork,
)
from ai_task_assistant.contracts.messages import BrokerMessage
from ai_task_assistant.domain.notifications import Notification
from ai_task_assistant.domain.tasks import Task


@dataclass(frozen=True, slots=True)
class OutboxLease:
    message: BrokerMessage
    available_at: datetime
    token: UUID
    lease_until: datetime
    publication_attempts: int


@dataclass(frozen=True, slots=True)
class TaskAttempt:
    task_id: UUID
    attempt_number: int
    lease_token: UUID
    started_at: datetime
    outcome: str
    finished_at: datetime | None = None
    error_code: str | None = None


@dataclass(frozen=True, slots=True)
class NotificationChunk:
    notification_id: UUID
    chunk_index: int
    text: str
    telegram_message_id: int | None = None


class DispatchOutbox(Protocol):
    async def add(self, message: BrokerMessage, *, available_at: datetime) -> None: ...

    async def claim_due(
        self, *, now: datetime, lease_seconds: int, limit: int = 100
    ) -> list[OutboxLease]: ...

    async def mark_published(self, message_id: UUID, *, token: UUID, now: datetime) -> None: ...

    async def release(
        self,
        message_id: UUID,
        *,
        token: UUID,
        now: datetime,
        available_at: datetime,
        error_code: str,
    ) -> None: ...


class DuplicateUpdate(ValueError):
    def __init__(self, task_id: UUID | None):
        super().__init__("Telegram update already admitted")
        self.task_id = task_id


class DurableTasks(TaskRepository, Protocol):
    async def get(self, task_id: UUID) -> Task | None: ...

    async def save_claimed(
        self, task: Task, *, token: UUID, now: datetime, available_at: datetime | None = None
    ) -> None: ...

    async def attempts(self, task_id: UUID) -> list[TaskAttempt]: ...

    async def recover_expired(
        self, *, now: datetime, available_at: datetime, max_attempts: int, limit: int = 100
    ) -> list[Task]: ...


class DurableUpdates(ProcessedUpdateRepository, Protocol):
    async def contains(self, *, bot_id: int, update_id: int) -> bool: ...

    async def reserve(
        self, *, bot_id: int, update_id: int, task_id: UUID | None = None
    ) -> bool: ...

    async def add(self, *, bot_id: int, update_id: int, task_id: UUID | None) -> None: ...


class DurableNotifications(NotificationRepository, Protocol):
    async def get(self, notification_id: UUID) -> Notification | None: ...

    async def claim(
        self,
        notification_id: UUID,
        *,
        generation: int,
        now: datetime,
        lease_seconds: int,
        max_attempts: int,
    ) -> Notification | None: ...

    async def save_claimed(
        self,
        notification: Notification,
        *,
        token: UUID,
        now: datetime,
        available_at: datetime | None = None,
    ) -> None: ...

    async def chunks(self, notification_id: UUID) -> list[NotificationChunk]: ...

    async def prepare_chunks(
        self, notification_id: UUID, texts: list[str], *, token: UUID, now: datetime
    ) -> None: ...

    async def record_chunk(
        self,
        notification_id: UUID,
        index: int,
        *,
        telegram_message_id: int,
        token: UUID,
        now: datetime,
    ) -> None: ...

    async def recover_expired(
        self, *, now: datetime, available_at: datetime, max_attempts: int, limit: int = 100
    ) -> list[Notification]: ...


class RuntimeControls(Protocol):
    async def acquire_rate(self, intervals: dict[str, float], *, now: datetime) -> datetime: ...

    async def heartbeat(self, *, instance_id: UUID, role: str, now: datetime) -> None: ...

    async def status(self, *, now: datetime, stale_seconds: float = 120) -> dict: ...


class DispatchUnitOfWork(UnitOfWork, Protocol):
    tasks: DurableTasks
    updates: DurableUpdates
    notifications: DurableNotifications
    outbox: DispatchOutbox
    controls: RuntimeControls


type UnitOfWorkFactory = Callable[[], DispatchUnitOfWork]
