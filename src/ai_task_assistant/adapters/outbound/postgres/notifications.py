"""Persist notification intents independently from AI task outcomes."""

from dataclasses import fields
from datetime import datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ai_task_assistant.adapters.outbound.postgres.models import ChunkRow, NotificationRow, TaskRow
from ai_task_assistant.application.ports.platform import NotificationChunk
from ai_task_assistant.domain.errors import InvalidTransition, StaleLease
from ai_task_assistant.domain.notifications import Notification, NotificationStatus
from ai_task_assistant.domain.recovery import recover_notification
from ai_task_assistant.domain.tasks import require_aware


def snapshot(row: NotificationRow) -> Notification:
    data = {field.name: getattr(row, field.name) for field in fields(Notification)}
    data["status"] = NotificationStatus(row.status)
    return Notification(**data)


class PostgresNotifications:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def add(self, notification: Notification) -> None:
        if notification.task_id is not None:
            await self.session.scalar(
                select(TaskRow.id).where(TaskRow.id == notification.task_id).with_for_update()
            )
        self.session.add(
            NotificationRow(
                **{field.name: getattr(notification, field.name) for field in fields(Notification)}
            )
        )
        await self.session.flush()

    async def get(self, notification_id: UUID) -> Notification | None:
        row = await self.session.scalar(
            select(NotificationRow)
            .where(NotificationRow.id == notification_id)
            .execution_options(populate_existing=True)
        )
        return snapshot(row) if row else None

    async def for_task(self, task_id: UUID) -> list[Notification]:
        rows = await self.session.scalars(
            select(NotificationRow)
            .where(NotificationRow.task_id == task_id)
            .order_by(NotificationRow.ordinal)
        )
        return [snapshot(row) for row in rows]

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
        initial = await self.session.get(NotificationRow, notification_id)
        if initial is None:
            return None
        if initial.task_id is not None:
            await self.session.scalar(
                select(TaskRow.id).where(TaskRow.id == initial.task_id).with_for_update()
            )
        row = await self.session.scalar(
            select(NotificationRow)
            .where(NotificationRow.id == notification_id, NotificationRow.available_at <= now)
            .with_for_update(skip_locked=True)
            .execution_options(populate_existing=True)
        )
        if row is None:
            return None
        if row.task_id is not None:
            earlier = await self.session.scalar(
                select(NotificationRow.id)
                .where(
                    NotificationRow.task_id == row.task_id,
                    NotificationRow.ordinal < row.ordinal,
                    NotificationRow.status.not_in(
                        [NotificationStatus.DELIVERED, NotificationStatus.FAILED]
                    ),
                )
                .limit(1)
            )
            if earlier is not None:
                return None
        try:
            claimed = snapshot(row).claim(
                generation=generation,
                now=now,
                lease_seconds=lease_seconds,
                max_attempts=row.attempt_limit or max_attempts,
            )
        except InvalidTransition:
            return None
        row.attempt_limit = row.attempt_limit or max_attempts
        for field in fields(Notification):
            setattr(row, field.name, getattr(claimed, field.name))
        await self.session.flush()
        return claimed

    async def _held(self, notification_id: UUID, token: UUID, now: datetime) -> NotificationRow:
        row = await self.session.scalar(
            select(NotificationRow)
            .where(NotificationRow.id == notification_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if row is None:
            raise StaleLease("Notification no longer exists")
        snapshot(row)._check_lease(token, now)
        return row

    async def save_claimed(
        self,
        notification: Notification,
        *,
        token: UUID,
        now: datetime,
        available_at: datetime | None = None,
    ) -> None:
        row = await self._held(notification.id, token, now)
        current = snapshot(row)
        if notification.status == NotificationStatus.DELIVERED:
            chunks = await self.chunks(notification.id)
            if not chunks or any(c.telegram_message_id is None for c in chunks):
                raise InvalidTransition("Save every successful chunk before delivery completes")
            expected = current.deliver(token=token, now=now)
        elif notification.status == NotificationStatus.FAILED:
            expected = current.fail(token=token, now=now)
        elif notification.status == NotificationStatus.RETRY_SCHEDULED:
            expected = current.schedule_retry(token=token, now=now, max_attempts=row.attempt_limit)
        else:
            raise InvalidTransition("Invalid notification outcome")
        if notification != expected:
            raise InvalidTransition("Outcome does not match the stored notification")
        if available_at is not None:
            require_aware(available_at)
            if available_at < now:
                raise ValueError("Retry cannot precede its decision")
        for field in fields(Notification):
            setattr(row, field.name, getattr(notification, field.name))
        if notification.status == NotificationStatus.RETRY_SCHEDULED:
            row.available_at = available_at or now
        await self.session.flush()

    async def chunks(self, notification_id: UUID) -> list[NotificationChunk]:
        rows = await self.session.scalars(
            select(ChunkRow)
            .where(ChunkRow.notification_id == notification_id)
            .order_by(ChunkRow.chunk_index)
        )
        return [
            NotificationChunk(
                row.notification_id, row.chunk_index, row.text, row.telegram_message_id
            )
            for row in rows
        ]

    async def prepare_chunks(
        self, notification_id: UUID, texts: list[str], *, token: UUID, now: datetime
    ) -> None:
        row = await self._held(notification_id, token, now)
        if not texts or any(not value for value in texts) or "".join(texts) != row.text:
            raise ValueError("Chunks must preserve the entire saved reply")
        existing = await self.chunks(notification_id)
        if existing:
            if [chunk.text for chunk in existing] != texts:
                raise InvalidTransition("Chunk boundaries cannot change on retry")
            return
        self.session.add_all(
            [
                ChunkRow(notification_id=notification_id, chunk_index=index, text=value)
                for index, value in enumerate(texts)
            ]
        )
        await self.session.flush()

    async def record_chunk(
        self,
        notification_id: UUID,
        index: int,
        *,
        telegram_message_id: int,
        token: UUID,
        now: datetime,
    ) -> None:
        await self._held(notification_id, token, now)
        chunks = await self.chunks(notification_id)
        if index < 0 or index >= len(chunks) or telegram_message_id <= 0:
            raise ValueError("Invalid chunk or Telegram message ID")
        if any(c.telegram_message_id is None for c in chunks[:index]):
            raise InvalidTransition("Send chunks in order")
        chunk = await self.session.get(ChunkRow, (notification_id, index))
        if (
            chunk.telegram_message_id is not None
            and chunk.telegram_message_id != telegram_message_id
        ):
            raise InvalidTransition("A known successful chunk cannot be replaced")
        chunk.telegram_message_id = telegram_message_id
        await self.session.flush()

    async def recover_expired(
        self, *, now: datetime, available_at: datetime, max_attempts: int, limit: int = 100
    ) -> list[Notification]:
        require_aware(now)
        require_aware(available_at)
        if max_attempts <= 0 or not 1 <= limit <= 1000 or available_at < now:
            raise ValueError("Invalid recovery bounds")
        rows = await self.session.scalars(
            select(NotificationRow)
            .where(
                NotificationRow.status == NotificationStatus.SENDING,
                NotificationRow.lease_until <= now,
            )
            .order_by(NotificationRow.lease_until, NotificationRow.id)
            .limit(limit)
            .with_for_update(skip_locked=True)
            .execution_options(populate_existing=True)
        )
        recovered = []
        for row in rows:
            chunks = await self.chunks(row.id)
            current = recover_notification(
                snapshot(row),
                now=now,
                max_attempts=row.attempt_limit or max_attempts,
                all_chunks_sent=bool(chunks)
                and all(c.telegram_message_id is not None for c in chunks),
            )
            for field in fields(Notification):
                setattr(row, field.name, getattr(current, field.name))
            row.available_at = available_at
            recovered.append(current)
        await self.session.flush()
        return recovered
