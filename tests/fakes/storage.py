"""Single-process snapshots for unit tests, not a substitute for SQL concurrency tests."""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass, field
from datetime import datetime
from types import TracebackType
from uuid import UUID

from ai_task_assistant.application.ports.platform import DuplicateUpdate
from ai_task_assistant.contracts.messages import BrokerMessage
from ai_task_assistant.domain.errors import InvalidTransition, StaleLease
from ai_task_assistant.domain.notifications import Notification
from ai_task_assistant.domain.tasks import Task


@dataclass
class MemoryStore:
    tasks: dict[UUID, Task] = field(default_factory=dict)
    updates: dict[tuple[int, int], UUID | None] = field(default_factory=dict)
    notifications: dict[UUID, Notification] = field(default_factory=dict)
    outbox: dict[UUID, tuple[BrokerMessage, datetime]] = field(default_factory=dict)


class MemoryTasks:
    def __init__(self, store: MemoryStore) -> None:
        self.store = store

    async def add(self, task: Task) -> None:
        if task.id in self.store.tasks:
            raise ValueError("Duplicate task ID")
        self.store.tasks[task.id] = task

    async def get_owned(self, task_id: UUID, *, user_id: int, chat_id: int) -> Task | None:
        task = self.store.tasks.get(task_id)
        return task if task and task.belongs_to(user_id=user_id, chat_id=chat_id) else None

    async def history(self, *, user_id: int, chat_id: int, limit: int = 10) -> list[Task]:
        if limit <= 0:
            raise ValueError("History limit must be positive")
        tasks = [
            t for t in self.store.tasks.values() if t.belongs_to(user_id=user_id, chat_id=chat_id)
        ]
        return sorted(tasks, key=lambda t: (t.created_at, t.id.int), reverse=True)[:limit]

    async def claim(
        self,
        task_id: UUID,
        *,
        generation: int,
        now: datetime,
        lease_seconds: int,
        max_attempts: int,
    ) -> Task | None:
        current = self.store.tasks.get(task_id)
        if current is None:
            return None
        try:
            claimed = current.claim(
                generation=generation,
                now=now,
                lease_seconds=lease_seconds,
                max_attempts=max_attempts,
            )
        except InvalidTransition:
            return None
        self.store.tasks[task_id] = claimed
        return claimed

    async def save_claimed(self, task: Task, *, token: UUID, now: datetime) -> None:
        current = self.store.tasks.get(task.id)
        if current is None:
            raise StaleLease("Task no longer exists")
        current._check_lease(token, now)
        self.store.tasks[task.id] = task


class MemoryUpdates:
    def __init__(self, store: MemoryStore) -> None:
        self.store = store

    async def find(self, *, bot_id: int, update_id: int) -> UUID | None:
        return self.store.updates.get((bot_id, update_id))

    async def contains(self, *, bot_id: int, update_id: int) -> bool:
        return (bot_id, update_id) in self.store.updates

    async def reserve(self, *, bot_id: int, update_id: int, task_id: UUID | None = None) -> bool:
        key = (bot_id, update_id)
        if key in self.store.updates:
            return False
        self.store.updates[key] = task_id
        return True

    async def add(self, *, bot_id: int, update_id: int, task_id: UUID | None) -> None:
        if not await self.reserve(bot_id=bot_id, update_id=update_id, task_id=task_id):
            raise DuplicateUpdate(await self.find(bot_id=bot_id, update_id=update_id))


class MemoryOutbox:
    def __init__(self, store: MemoryStore) -> None:
        self.store = store

    async def add(self, message: BrokerMessage, *, available_at: datetime) -> None:
        if message.message_id in self.store.outbox:
            raise ValueError("Duplicate outbox message")
        self.store.outbox[message.message_id] = (message, available_at)


class MemoryNotifications:
    def __init__(self, store: MemoryStore) -> None:
        self.store = store

    async def add(self, notification: Notification) -> None:
        if notification.id in self.store.notifications:
            raise ValueError("Duplicate notification")
        self.store.notifications[notification.id] = notification

    async def for_task(self, task_id: UUID) -> list[Notification]:
        return sorted(
            [n for n in self.store.notifications.values() if n.task_id == task_id],
            key=lambda n: n.ordinal,
        )


class MemoryUnitOfWork:
    def __init__(self, store: MemoryStore) -> None:
        self.store = store

    async def __aenter__(self) -> MemoryUnitOfWork:
        self._reset()
        return self

    def _reset(self) -> None:
        self.working = deepcopy(self.store)
        self.tasks = MemoryTasks(self.working)
        self.updates = MemoryUpdates(self.working)
        self.outbox = MemoryOutbox(self.working)
        self.notifications = MemoryNotifications(self.working)

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        await self.rollback()

    async def commit(self) -> None:
        self.store.tasks = deepcopy(self.working.tasks)
        self.store.updates = deepcopy(self.working.updates)
        self.store.outbox = deepcopy(self.working.outbox)
        self.store.notifications = deepcopy(self.working.notifications)

    async def rollback(self) -> None:
        self._reset()
