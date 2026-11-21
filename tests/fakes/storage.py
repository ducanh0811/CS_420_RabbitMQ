"""Serial snapshots for unit tests, not a substitute for SQL concurrency tests.

Overlapping units of work can overwrite one another: this fake is not concurrency
safe and establishes no database isolation, crash recovery, or durability guarantees.
Initial notifications are immediately due because their domain snapshot has no
creation timestamp; explicit retry deadlines are retained.
"""

from __future__ import annotations

from collections import Counter
from copy import deepcopy
from dataclasses import dataclass, field, fields, replace
from datetime import datetime, timedelta
from types import TracebackType
from uuid import UUID, uuid4

from ai_task_assistant.application.ports.platform import (
    DuplicateUpdate,
    NotificationChunk,
    OutboxLease,
    TaskAttempt,
)
from ai_task_assistant.contracts.messages import BrokerMessage
from ai_task_assistant.domain.errors import InvalidTransition, StaleLease
from ai_task_assistant.domain.notifications import Notification, NotificationStatus
from ai_task_assistant.domain.recovery import recover_notification, recover_task
from ai_task_assistant.domain.tasks import Task, TaskStatus, require_aware


@dataclass
class MemoryStore:
    tasks: dict[UUID, Task] = field(default_factory=dict)
    updates: dict[tuple[int, int], UUID | None] = field(default_factory=dict)
    notifications: dict[UUID, Notification] = field(default_factory=dict)
    outbox: dict[UUID, tuple[BrokerMessage, datetime]] = field(default_factory=dict)
    task_due: dict[UUID, datetime] = field(default_factory=dict)
    task_limits: dict[UUID, int] = field(default_factory=dict)
    task_attempts: dict[tuple[UUID, int], TaskAttempt] = field(default_factory=dict)
    notification_due: dict[UUID, datetime] = field(default_factory=dict)
    notification_limits: dict[UUID, int] = field(default_factory=dict)
    notification_chunks: dict[UUID, list[NotificationChunk]] = field(default_factory=dict)
    outbox_leases: dict[UUID, OutboxLease] = field(default_factory=dict)
    publication_attempts: dict[UUID, int] = field(default_factory=dict)
    published_at: dict[UUID, datetime] = field(default_factory=dict)
    publication_errors: dict[UUID, str] = field(default_factory=dict)
    rate_gates: dict[str, datetime] = field(default_factory=dict)
    heartbeats: dict[UUID, tuple[str, datetime]] = field(default_factory=dict)


class MemoryTasks:
    def __init__(self, store: MemoryStore) -> None:
        self.store = store

    async def add(self, task: Task) -> None:
        if task.id in self.store.tasks:
            raise ValueError("Duplicate task ID")
        self.store.tasks[task.id] = task
        self.store.task_due[task.id] = task.created_at

    async def get(self, task_id: UUID) -> Task | None:
        return self.store.tasks.get(task_id)

    async def get_owned(self, task_id: UUID, *, user_id: int, chat_id: int) -> Task | None:
        task = self.store.tasks.get(task_id)
        return task if task and task.belongs_to(user_id=user_id, chat_id=chat_id) else None

    async def history(self, *, user_id: int, chat_id: int, limit: int = 10) -> list[Task]:
        if not 1 <= limit <= 100:
            raise ValueError("History limit must be between 1 and 100")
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
        require_aware(now)
        if lease_seconds <= 0 or max_attempts <= 0 or generation < 0:
            raise ValueError("Invalid task claim bounds")
        current = self.store.tasks.get(task_id)
        if current is None or self.store.task_due.get(task_id, current.created_at) > now:
            return None
        try:
            claimed = current.claim(
                generation=generation,
                now=now,
                lease_seconds=lease_seconds,
                max_attempts=self.store.task_limits.get(task_id, max_attempts),
            )
        except InvalidTransition:
            return None
        self.store.tasks[task_id] = claimed
        self.store.task_limits.setdefault(task_id, max_attempts)
        self.store.task_attempts[task_id, claimed.attempt_count] = TaskAttempt(
            task_id, claimed.attempt_count, claimed.lease_token, now, "processing"
        )
        return claimed

    async def save_claimed(
        self, task: Task, *, token: UUID, now: datetime, available_at: datetime | None = None
    ) -> None:
        require_aware(now)
        _validate_due(now, available_at)
        current = self.store.tasks.get(task.id)
        if current is None:
            raise StaleLease("Task no longer exists")
        current._check_lease(token, now)
        if task.status == TaskStatus.COMPLETED:
            expected = current.complete(token=token, result_text=task.result_text or "", now=now)
        elif task.status == TaskStatus.FAILED:
            expected = current.fail(token=token, error_code=task.error_code or "", now=now)
        elif task.status == TaskStatus.RETRY_SCHEDULED:
            expected = current.schedule_retry(
                token=token, now=now, max_attempts=self.store.task_limits[task.id]
            )
        else:
            raise InvalidTransition("Invalid task outcome")
        if expected != task:
            raise InvalidTransition("Outcome does not match the stored task and lease")
        self.store.tasks[task.id] = task
        if task.status == TaskStatus.RETRY_SCHEDULED:
            self.store.task_due[task.id] = available_at or now
        key = task.id, task.attempt_count
        self.store.task_attempts[key] = replace(
            self.store.task_attempts[key],
            finished_at=now,
            outcome=task.status.value,
            error_code=task.error_code,
        )

    async def attempts(self, task_id: UUID) -> list[TaskAttempt]:
        return sorted(
            [a for a in self.store.task_attempts.values() if a.task_id == task_id],
            key=lambda a: a.attempt_number,
        )

    async def recover_expired(
        self, *, now: datetime, available_at: datetime, max_attempts: int, limit: int = 100
    ) -> list[Task]:
        _validate_recovery(now, available_at, max_attempts, limit)
        expired = sorted(
            [
                t
                for t in self.store.tasks.values()
                if t.status == TaskStatus.PROCESSING and t.lease_until <= now
            ],
            key=lambda t: (t.lease_until, t.id),
        )[:limit]
        recovered = []
        for task in expired:
            current = recover_task(
                task, now=now, max_attempts=self.store.task_limits.get(task.id, max_attempts)
            )
            self.store.tasks[task.id] = current
            self.store.task_due[task.id] = available_at
            key = task.id, task.attempt_count
            if key in self.store.task_attempts:
                self.store.task_attempts[key] = replace(
                    self.store.task_attempts[key],
                    finished_at=now,
                    outcome="lease_expired",
                    error_code="processing_lease_expired",
                )
            recovered.append(current)
        return recovered


def _validate_due(now: datetime, available_at: datetime | None) -> None:
    if available_at is not None:
        require_aware(available_at)
        if available_at < now:
            raise ValueError("Retry cannot precede its decision")


def _validate_recovery(
    now: datetime, available_at: datetime, max_attempts: int, limit: int
) -> None:
    require_aware(now)
    _validate_due(now, available_at)
    if max_attempts <= 0 or not 1 <= limit <= 1000:
        raise ValueError("Invalid recovery bounds")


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
        require_aware(available_at)
        if message.message_id in self.store.outbox:
            raise ValueError("Duplicate outbox message")
        self.store.outbox[message.message_id] = (message, available_at)

    async def claim_due(
        self, *, now: datetime, lease_seconds: int, limit: int = 100
    ) -> list[OutboxLease]:
        require_aware(now)
        if lease_seconds <= 0 or not 1 <= limit <= 1000:
            raise ValueError("Invalid publication lease or batch size")
        eligible = sorted(
            [
                (key, message, due)
                for key, (message, due) in self.store.outbox.items()
                if key not in self.store.published_at
                and due <= now
                and (
                    key not in self.store.outbox_leases
                    or self.store.outbox_leases[key].lease_until <= now
                )
            ],
            key=lambda row: (row[2], row[0]),
        )[:limit]
        result = []
        for key, message, due in eligible:
            count = self.store.publication_attempts.get(key, 0) + 1
            lease = OutboxLease(
                message, due, uuid4(), now + timedelta(seconds=lease_seconds), count
            )
            self.store.publication_attempts[key] = count
            self.store.outbox_leases[key] = lease
            result.append(lease)
        return result

    def _held(self, message_id: UUID, token: UUID, now: datetime) -> OutboxLease:
        require_aware(now)
        lease = self.store.outbox_leases.get(message_id)
        if (
            lease is None
            or lease.token != token
            or lease.lease_until <= now
            or message_id in self.store.published_at
        ):
            raise StaleLease("Publication claim is absent, expired, or replaced")
        return lease

    async def mark_published(self, message_id: UUID, *, token: UUID, now: datetime) -> None:
        self._held(message_id, token, now)
        self.store.published_at[message_id] = now
        self.store.outbox_leases.pop(message_id)
        self.store.publication_errors.pop(message_id, None)

    async def release(
        self,
        message_id: UUID,
        *,
        token: UUID,
        now: datetime,
        available_at: datetime,
        error_code: str,
    ) -> None:
        _validate_due(now, available_at)
        if not error_code or len(error_code) > 100:
            raise ValueError("Invalid publication retry")
        self._held(message_id, token, now)
        message, _ = self.store.outbox[message_id]
        self.store.outbox[message_id] = message, available_at
        self.store.publication_errors[message_id] = error_code
        self.store.outbox_leases.pop(message_id)

    async def pending_count(self) -> int:
        return len(self.store.outbox.keys() - self.store.published_at.keys())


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

    async def get(self, notification_id: UUID) -> Notification | None:
        return self.store.notifications.get(notification_id)

    async def claim(
        self,
        notification_id: UUID,
        *,
        generation: int,
        now: datetime,
        lease_seconds: int,
        max_attempts: int,
    ) -> Notification | None:
        require_aware(now)
        current = self.store.notifications.get(notification_id)
        if current is None or self.store.notification_due.get(notification_id, now) > now:
            return None
        if current.task_id is not None and any(
            n.ordinal < current.ordinal
            and n.status not in (NotificationStatus.DELIVERED, NotificationStatus.FAILED)
            for n in await self.for_task(current.task_id)
        ):
            return None
        try:
            claimed = current.claim(
                generation=generation,
                now=now,
                lease_seconds=lease_seconds,
                max_attempts=self.store.notification_limits.get(notification_id, max_attempts),
            )
        except InvalidTransition:
            return None
        self.store.notification_limits.setdefault(notification_id, max_attempts)
        self.store.notifications[notification_id] = claimed
        return claimed

    def _held(self, notification_id: UUID, token: UUID, now: datetime) -> Notification:
        current = self.store.notifications.get(notification_id)
        if current is None:
            raise StaleLease("Notification no longer exists")
        current._check_lease(token, now)
        return current

    async def save_claimed(
        self,
        notification: Notification,
        *,
        token: UUID,
        now: datetime,
        available_at: datetime | None = None,
    ) -> None:
        current = self._held(notification.id, token, now)
        if notification.status == NotificationStatus.DELIVERED:
            chunks = await self.chunks(notification.id)
            if not chunks or any(c.telegram_message_id is None for c in chunks):
                raise InvalidTransition("Save every successful chunk before delivery completes")
            expected = current.deliver(token=token, now=now)
        elif notification.status == NotificationStatus.FAILED:
            expected = current.fail(token=token, now=now)
        elif notification.status == NotificationStatus.RETRY_SCHEDULED:
            expected = current.schedule_retry(
                token=token, now=now, max_attempts=self.store.notification_limits[notification.id]
            )
        else:
            raise InvalidTransition("Invalid notification outcome")
        if expected != notification:
            raise InvalidTransition("Outcome does not match the stored notification")
        _validate_due(now, available_at)
        self.store.notifications[notification.id] = notification
        if notification.status == NotificationStatus.RETRY_SCHEDULED:
            self.store.notification_due[notification.id] = available_at or now

    async def chunks(self, notification_id: UUID) -> list[NotificationChunk]:
        return list(self.store.notification_chunks.get(notification_id, []))

    async def prepare_chunks(
        self, notification_id: UUID, texts: list[str], *, token: UUID, now: datetime
    ) -> None:
        current = self._held(notification_id, token, now)
        if not texts or any(not text for text in texts) or "".join(texts) != current.text:
            raise ValueError("Chunks must preserve the entire saved reply")
        existing = await self.chunks(notification_id)
        if existing:
            if [chunk.text for chunk in existing] != texts:
                raise InvalidTransition("Chunk boundaries cannot change on retry")
            return
        self.store.notification_chunks[notification_id] = [
            NotificationChunk(notification_id, index, text) for index, text in enumerate(texts)
        ]

    async def record_chunk(
        self,
        notification_id: UUID,
        index: int,
        *,
        telegram_message_id: int,
        token: UUID,
        now: datetime,
    ) -> None:
        self._held(notification_id, token, now)
        chunks = await self.chunks(notification_id)
        if index < 0 or index >= len(chunks) or telegram_message_id <= 0:
            raise ValueError("Invalid chunk or Telegram message ID")
        if any(c.telegram_message_id is None for c in chunks[:index]):
            raise InvalidTransition("Send chunks in order")
        chunk = chunks[index]
        if (
            chunk.telegram_message_id is not None
            and chunk.telegram_message_id != telegram_message_id
        ):
            raise InvalidTransition("A known successful chunk cannot be replaced")
        self.store.notification_chunks[notification_id][index] = replace(
            chunk, telegram_message_id=telegram_message_id
        )

    async def recover_expired(
        self, *, now: datetime, available_at: datetime, max_attempts: int, limit: int = 100
    ) -> list[Notification]:
        _validate_recovery(now, available_at, max_attempts, limit)
        expired = sorted(
            [
                n
                for n in self.store.notifications.values()
                if n.status == NotificationStatus.SENDING and n.lease_until <= now
            ],
            key=lambda n: (n.lease_until, n.id),
        )[:limit]
        recovered = []
        for notification in expired:
            chunks = await self.chunks(notification.id)
            current = recover_notification(
                notification,
                now=now,
                max_attempts=self.store.notification_limits.get(notification.id, max_attempts),
                all_chunks_sent=bool(chunks)
                and all(c.telegram_message_id is not None for c in chunks),
            )
            self.store.notifications[notification.id] = current
            self.store.notification_due[notification.id] = available_at
            recovered.append(current)
        return recovered


class MemoryControls:
    def __init__(self, store: MemoryStore) -> None:
        self.store = store

    async def acquire_rate(self, intervals: dict[str, float], *, now: datetime) -> datetime:
        require_aware(now)
        if not intervals or any(
            not key or len(key) > 200 or seconds <= 0 for key, seconds in intervals.items()
        ):
            raise ValueError("Rate gates require named, positive intervals")
        ready = max(now, *(self.store.rate_gates.get(key, now) for key in intervals))
        if ready <= now:
            for key, seconds in intervals.items():
                self.store.rate_gates[key] = now + timedelta(seconds=seconds)
        return ready

    async def heartbeat(self, *, instance_id: UUID, role: str, now: datetime) -> None:
        require_aware(now)
        if role not in {"gateway", "dispatcher", "worker", "notifier"}:
            raise ValueError("Unknown runtime role")
        previous = self.store.heartbeats.get(instance_id)
        if previous is None or previous[1] <= now:
            self.store.heartbeats[instance_id] = role, now

    async def status(self, *, now: datetime, stale_seconds: float = 120) -> dict:
        require_aware(now)
        if stale_seconds <= 0:
            raise ValueError("Heartbeat lifetime must be positive")
        pending = [
            due for key, (_, due) in self.store.outbox.items() if key not in self.store.published_at
        ]
        oldest = min((due for due in pending if due <= now), default=None)
        return {
            "tasks": dict(Counter(t.status.value for t in self.store.tasks.values())),
            "notifications": dict(
                Counter(n.status.value for n in self.store.notifications.values())
            ),
            "pending_outbox": len(pending),
            "oldest_due_outbox_seconds": (now - oldest).total_seconds() if oldest else None,
            "active_roles": sorted(
                {
                    role
                    for role, updated in self.store.heartbeats.values()
                    if updated >= now - timedelta(seconds=stale_seconds)
                }
            ),
        }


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
        self.controls = MemoryControls(self.working)

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        await self.rollback()

    async def commit(self) -> None:
        for item in fields(MemoryStore):
            setattr(self.store, item.name, deepcopy(getattr(self.working, item.name)))

    async def rollback(self) -> None:
        self._reset()
