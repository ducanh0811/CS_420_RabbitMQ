"""Shared rate gates, process heartbeats, and payload-free operational counts."""

from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from ai_task_assistant.adapters.outbound.postgres.models import (
    HeartbeatRow,
    NotificationRow,
    OutboxRow,
    RateGateRow,
    TaskRow,
)
from ai_task_assistant.domain.tasks import require_aware


class PostgresControls:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def acquire_rate(self, intervals: dict[str, float], *, now: datetime) -> datetime:
        """Return now after atomically reserving every gate, or earliest retry time.

        A denied request reserves nothing. Callers commit the reservation BEFORE
        sending, and never hold the SQL transaction during the external request.
        """
        require_aware(now)
        if not intervals or any(
            not key or len(key) > 200 or seconds <= 0 for key, seconds in intervals.items()
        ):
            raise ValueError("Rate gates require named, positive intervals")
        for key in sorted(intervals):
            await self.session.execute(
                insert(RateGateRow)
                .values(key=key, next_at=now)
                .on_conflict_do_nothing(index_elements=[RateGateRow.key])
            )
        rows = list(
            await self.session.scalars(
                select(RateGateRow)
                .where(RateGateRow.key.in_(intervals))
                .order_by(RateGateRow.key)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        )
        ready = max(now, *(row.next_at for row in rows))
        if ready <= now:
            for row in rows:
                row.next_at = now + timedelta(seconds=intervals[row.key])
            await self.session.flush()
        return ready

    async def heartbeat(self, *, instance_id: UUID, role: str, now: datetime) -> None:
        require_aware(now)
        if role not in {"gateway", "dispatcher", "worker", "notifier"}:
            raise ValueError("Unknown runtime role")
        statement = insert(HeartbeatRow).values(instance_id=instance_id, role=role, updated_at=now)
        await self.session.execute(
            statement.on_conflict_do_update(
                index_elements=[HeartbeatRow.instance_id],
                set_={"updated_at": now, "role": role},
                where=HeartbeatRow.updated_at <= now,
            )
        )

    async def status(self, *, now: datetime, stale_seconds: float = 120) -> dict:
        require_aware(now)
        if stale_seconds <= 0:
            raise ValueError("Heartbeat lifetime must be positive")
        task_counts = dict(
            (
                await self.session.execute(
                    select(TaskRow.status, func.count()).group_by(TaskRow.status)
                )
            ).all()
        )
        notification_counts = dict(
            (
                await self.session.execute(
                    select(NotificationRow.status, func.count()).group_by(NotificationRow.status)
                )
            ).all()
        )
        pending = OutboxRow.published_at.is_(None)
        outbox_count = await self.session.scalar(
            select(func.count()).select_from(OutboxRow).where(pending)
        )
        oldest = await self.session.scalar(
            select(func.min(OutboxRow.available_at)).where(pending, OutboxRow.available_at <= now)
        )
        roles = list(
            await self.session.scalars(
                select(HeartbeatRow.role)
                .where(HeartbeatRow.updated_at >= now - timedelta(seconds=stale_seconds))
                .distinct()
            )
        )
        return {
            "tasks": task_counts,
            "notifications": notification_counts,
            "pending_outbox": outbox_count,
            "oldest_due_outbox_seconds": max(0, (now - oldest).total_seconds()) if oldest else None,
            "active_roles": sorted(roles),
        }
