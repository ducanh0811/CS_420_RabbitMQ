"""Task writes and claims stay inside the caller's PostgreSQL transaction."""

from dataclasses import fields
from datetime import datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ai_task_assistant.adapters.outbound.postgres.models import AttemptRow, TaskRow
from ai_task_assistant.application.ports.platform import TaskAttempt
from ai_task_assistant.domain.errors import InvalidTransition, StaleLease
from ai_task_assistant.domain.recovery import recover_task
from ai_task_assistant.domain.tasks import Task, TaskKind, TaskStatus, require_aware


def snapshot(row: TaskRow) -> Task:
    data = {field.name: getattr(row, field.name) for field in fields(Task)}
    data["kind"], data["status"] = TaskKind(row.kind), TaskStatus(row.status)
    return Task(**data)


class PostgresTasks:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def add(self, task: Task) -> None:
        self.session.add(
            TaskRow(
                **{field.name: getattr(task, field.name) for field in fields(Task)},
                available_at=task.created_at,
            )
        )
        await self.session.flush()

    async def get(self, task_id: UUID) -> Task | None:
        row = await self.session.scalar(
            select(TaskRow).where(TaskRow.id == task_id).execution_options(populate_existing=True)
        )
        return snapshot(row) if row else None

    async def get_owned(self, task_id: UUID, *, user_id: int, chat_id: int) -> Task | None:
        row = await self.session.scalar(
            select(TaskRow).where(
                TaskRow.id == task_id, TaskRow.user_id == user_id, TaskRow.chat_id == chat_id
            )
        )
        return snapshot(row) if row else None

    async def history(self, *, user_id: int, chat_id: int, limit: int = 10) -> list[Task]:
        if not 1 <= limit <= 100:
            raise ValueError("History limit must be between 1 and 100")
        rows = await self.session.scalars(
            select(TaskRow)
            .where(TaskRow.user_id == user_id, TaskRow.chat_id == chat_id)
            .order_by(TaskRow.created_at.desc(), TaskRow.id.desc())
            .limit(limit)
        )
        return [snapshot(row) for row in rows]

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
        row = await self.session.scalar(
            select(TaskRow)
            .where(TaskRow.id == task_id, TaskRow.available_at <= now)
            .with_for_update(skip_locked=True)
            .execution_options(populate_existing=True)
        )
        if row is None:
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
        for field in fields(Task):
            setattr(row, field.name, getattr(claimed, field.name))
        self.session.add(
            AttemptRow(
                task_id=claimed.id,
                attempt_number=claimed.attempt_count,
                lease_token=claimed.lease_token,
                started_at=now,
                outcome="processing",
            )
        )
        await self.session.flush()
        return claimed

    async def save_claimed(
        self, task: Task, *, token: UUID, now: datetime, available_at: datetime | None = None
    ) -> None:
        require_aware(now)
        if available_at is not None:
            require_aware(available_at)
            if available_at < now:
                raise ValueError("Retry cannot be due before its decision")
        row = await self.session.scalar(
            select(TaskRow)
            .where(TaskRow.id == task.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if row is None:
            raise StaleLease("Task no longer exists")
        current = snapshot(row)
        current._check_lease(token, now)
        # Construct the only permitted outcome from the CURRENT locked snapshot.
        if task.status == TaskStatus.COMPLETED:
            expected = current.complete(token=token, result_text=task.result_text or "", now=now)
        elif task.status == TaskStatus.FAILED:
            expected = current.fail(token=token, error_code=task.error_code or "", now=now)
        elif task.status == TaskStatus.RETRY_SCHEDULED:
            expected = current.schedule_retry(token=token, now=now, max_attempts=row.attempt_limit)
        else:
            raise InvalidTransition("Save only a completed, failed, or retry-scheduled outcome")
        if expected != task:
            raise InvalidTransition("Outcome does not match the stored task and lease")
        for field in fields(Task):
            setattr(row, field.name, getattr(task, field.name))
        if task.status == TaskStatus.RETRY_SCHEDULED:
            row.available_at = available_at or now
        attempt = await self.session.get(AttemptRow, (task.id, task.attempt_count))
        attempt.finished_at, attempt.outcome, attempt.error_code = (
            now,
            task.status.value,
            task.error_code,
        )
        await self.session.flush()

    async def attempts(self, task_id: UUID) -> list[TaskAttempt]:
        rows = await self.session.scalars(
            select(AttemptRow)
            .where(AttemptRow.task_id == task_id)
            .order_by(AttemptRow.attempt_number)
        )
        return [
            TaskAttempt(**{field.name: getattr(row, field.name) for field in fields(TaskAttempt)})
            for row in rows
        ]

    async def recover_expired(
        self, *, now: datetime, available_at: datetime, max_attempts: int, limit: int = 100
    ) -> list[Task]:
        require_aware(now)
        require_aware(available_at)
        if max_attempts <= 0 or not 1 <= limit <= 1000 or available_at < now:
            raise ValueError("Invalid recovery bounds")
        rows = await self.session.scalars(
            select(TaskRow)
            .where(TaskRow.status == TaskStatus.PROCESSING, TaskRow.lease_until <= now)
            .order_by(TaskRow.lease_until, TaskRow.id)
            .limit(limit)
            .with_for_update(skip_locked=True)
            .execution_options(populate_existing=True)
        )
        recovered = []
        for row in rows:
            current = recover_task(
                snapshot(row), now=now, max_attempts=row.attempt_limit or max_attempts
            )
            for field in fields(Task):
                setattr(row, field.name, getattr(current, field.name))
            row.available_at = available_at
            attempt = await self.session.get(AttemptRow, (row.id, row.attempt_count))
            if attempt is not None:
                attempt.finished_at, attempt.outcome, attempt.error_code = (
                    now,
                    "lease_expired",
                    "processing_lease_expired",
                )
            recovered.append(current)
        await self.session.flush()
        return recovered
