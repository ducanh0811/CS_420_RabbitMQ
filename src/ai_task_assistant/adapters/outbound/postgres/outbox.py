"""Leased publication with stable message IDs and recoverable uncertain outcomes."""

import json
from datetime import datetime, timedelta
from uuid import UUID, uuid4

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from ai_task_assistant.adapters.outbound.postgres.models import OutboxRow
from ai_task_assistant.application.ports.platform import OutboxLease
from ai_task_assistant.contracts.messages import BrokerMessage, NotificationMessage, parse_message
from ai_task_assistant.domain.errors import StaleLease
from ai_task_assistant.domain.tasks import require_aware


class PostgresOutbox:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def add(self, message: BrokerMessage, *, available_at: datetime) -> None:
        require_aware(available_at)
        self.session.add(
            OutboxRow(
                id=message.message_id,
                payload=message.model_dump(mode="json"),
                available_at=available_at,
                task_id=getattr(message, "task_id", None),
                notification_id=message.notification_id
                if isinstance(message, NotificationMessage)
                else None,
            )
        )
        await self.session.flush()

    async def claim_due(
        self, *, now: datetime, lease_seconds: int, limit: int = 100
    ) -> list[OutboxLease]:
        require_aware(now)
        if lease_seconds <= 0 or not 1 <= limit <= 1000:
            raise ValueError("Publication lease and batch size must be positive and bounded")
        rows = await self.session.scalars(
            select(OutboxRow)
            .where(
                OutboxRow.published_at.is_(None),
                OutboxRow.available_at <= now,
                or_(OutboxRow.lease_until.is_(None), OutboxRow.lease_until <= now),
            )
            .order_by(OutboxRow.available_at, OutboxRow.id)
            .limit(limit)
            .with_for_update(skip_locked=True)
            .execution_options(populate_existing=True)
        )
        claims = []
        for row in rows:
            row.lease_token, row.lease_until = uuid4(), now + timedelta(seconds=lease_seconds)
            row.publication_attempts += 1
            claims.append(
                OutboxLease(
                    parse_message(json.dumps(row.payload)),
                    row.available_at,
                    row.lease_token,
                    row.lease_until,
                    row.publication_attempts,
                )
            )
        await self.session.flush()
        return claims

    async def _held(self, message_id: UUID, token: UUID, now: datetime) -> OutboxRow:
        require_aware(now)
        row = await self.session.scalar(
            select(OutboxRow)
            .where(
                OutboxRow.id == message_id,
                OutboxRow.published_at.is_(None),
                OutboxRow.lease_token == token,
                OutboxRow.lease_until > now,
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if row is None:
            raise StaleLease("Publication claim is absent, expired, or replaced")
        return row

    async def mark_published(self, message_id: UUID, *, token: UUID, now: datetime) -> None:
        row = await self._held(message_id, token, now)
        row.published_at, row.lease_token, row.lease_until, row.last_error = now, None, None, None
        await self.session.flush()

    async def release(
        self,
        message_id: UUID,
        *,
        token: UUID,
        now: datetime,
        available_at: datetime,
        error_code: str,
    ) -> None:
        require_aware(available_at)
        if available_at < now or not error_code or len(error_code) > 100:
            raise ValueError("Invalid publication retry")
        row = await self._held(message_id, token, now)
        row.available_at, row.last_error = available_at, error_code
        row.lease_token, row.lease_until = None, None
        await self.session.flush()

    async def pending_count(self) -> int:
        return (
            await self.session.scalar(
                select(func.count()).select_from(OutboxRow).where(OutboxRow.published_at.is_(None))
            )
        ) or 0
