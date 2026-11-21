"""Read-only, bounded admin views of recorded PostgreSQL workflow state."""

from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import String, cast, func, literal, or_, select, union_all

from ai_task_assistant.adapters.outbound.postgres.models import (
    AttemptRow,
    ChunkRow,
    HeartbeatRow,
    NotificationRow,
    OutboxRow,
    TaskRow,
)

TASK_STATUSES = ("queued", "processing", "retry_scheduled", "completed", "failed")
NOTIFICATION_STATUSES = ("pending", "sending", "retry_scheduled", "delivered", "failed")


def _page(limit, offset):
    if not 1 <= limit <= 100 or offset < 0:
        raise ValueError("limit must be 1..100 and offset nonnegative")


def _task(row):
    return {
        "id": str(row.id),
        "user_id": str(row.user_id),
        "chat_id": str(row.chat_id),
        "kind": row.kind,
        "status": row.status,
        "input_text": row.input_text,
        "prompt_version": row.prompt_version,
        "result_text": row.result_text,
        "error_code": row.error_code,
        "created_at": row.created_at,
        "model_id": row.model_id,
        "attempt_count": row.attempt_count,
        "dispatch_generation": row.dispatch_generation,
        "notifications": [],
    }


def _events(task_id=None):
    """Only timestamped records; notification status has no recorded transition time."""
    admission = select(
        (literal("admitted:") + cast(TaskRow.id, String)).label("id"),
        literal("admitted").label("type"),
        TaskRow.created_at.label("at"),
        literal("Task admitted").label("label"),
        literal("queued").label("status"),
        TaskRow.id.label("task_id"),
    )
    start = select(
        (
            literal("attempt-start:")
            + cast(AttemptRow.task_id, String)
            + literal(":")
            + cast(AttemptRow.attempt_number, String)
        ).label("id"),
        literal("attempt_started").label("type"),
        AttemptRow.started_at.label("at"),
        literal("AI attempt started").label("label"),
        literal("processing").label("status"),
        AttemptRow.task_id.label("task_id"),
    )
    finish = select(
        (
            literal("attempt-finish:")
            + cast(AttemptRow.task_id, String)
            + literal(":")
            + cast(AttemptRow.attempt_number, String)
        ).label("id"),
        literal("attempt_finished").label("type"),
        AttemptRow.finished_at.label("at"),
        literal("AI attempt finished").label("label"),
        AttemptRow.outcome.label("status"),
        AttemptRow.task_id.label("task_id"),
    ).where(AttemptRow.finished_at.is_not(None))
    publication = (
        select(
            (literal("published:") + cast(OutboxRow.id, String)).label("id"),
            literal("published").label("type"),
            OutboxRow.published_at.label("at"),
            literal("Broker publication confirmed").label("label"),
            literal("published").label("status"),
            func.coalesce(OutboxRow.task_id, NotificationRow.task_id).label("task_id"),
        )
        .outerjoin(NotificationRow, OutboxRow.notification_id == NotificationRow.id)
        .where(OutboxRow.published_at.is_not(None))
    )
    events = union_all(admission, start, finish, publication).subquery()
    query = select(events)
    if task_id is not None:
        query = query.where(events.c.task_id == task_id)
    return query.order_by(events.c.at.desc(), events.c.id.desc())


async def _timeline(session, *, task_id=None, limit=None):
    query = _events(task_id)
    if limit is not None:
        query = query.limit(limit)
    rows = (await session.execute(query)).mappings()
    return [{**row, "task_id": str(row["task_id"]) if row["task_id"] else None} for row in rows]


class PostgresDashboardReader:
    def __init__(self, sessions, *, stale_seconds=120, clock=None):
        self._sessions = sessions
        self._stale_seconds = stale_seconds
        self._clock = clock or (lambda: datetime.now(UTC))

    async def conversations(self, *, q="", status=None, kind=None, limit=50, offset=0):
        _page(limit, offset)
        predicates = []
        if status is not None:
            if status not in TASK_STATUSES:
                raise ValueError("unknown task status")
            predicates.append(TaskRow.status == status)
        if kind is not None:
            if kind not in ("ask", "summarize", "news"):
                raise ValueError("unknown task kind")
            predicates.append(TaskRow.kind == kind)
        if q:
            escaped = q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            pattern = "%" + escaped + "%"
            predicates.append(
                or_(
                    TaskRow.input_text.ilike(pattern, escape="\\"),
                    TaskRow.result_text.ilike(pattern, escape="\\"),
                    cast(TaskRow.user_id, String).ilike(pattern, escape="\\"),
                    cast(TaskRow.chat_id, String).ilike(pattern, escape="\\"),
                )
            )
        ranked = (
            select(
                TaskRow.user_id,
                TaskRow.chat_id,
                TaskRow.created_at,
                TaskRow.kind,
                TaskRow.status,
                func.substr(TaskRow.input_text, 1, 160).label("preview"),
                func.count()
                .over(partition_by=(TaskRow.user_id, TaskRow.chat_id))
                .label("task_count"),
                func.row_number()
                .over(
                    partition_by=(TaskRow.user_id, TaskRow.chat_id),
                    order_by=(TaskRow.created_at.desc(), TaskRow.id.desc()),
                )
                .label("rank"),
            )
            .where(*predicates)
            .subquery()
        )
        grouped = select(ranked).where(ranked.c.rank == 1).subquery()
        async with self._sessions() as session:
            total = await session.scalar(select(func.count()).select_from(grouped))
            rows = (
                await session.execute(
                    select(grouped)
                    .order_by(grouped.c.created_at.desc(), grouped.c.user_id, grouped.c.chat_id)
                    .limit(limit)
                    .offset(offset)
                )
            ).mappings()
            return {
                "total": total,
                "items": [
                    {
                        "user_id": str(r["user_id"]),
                        "chat_id": str(r["chat_id"]),
                        "task_count": r["task_count"],
                        "latest_at": r["created_at"],
                        "latest_kind": r["kind"],
                        "latest_status": r["status"],
                        "preview": r["preview"],
                    }
                    for r in rows
                ],
            }

    async def _tasks(self, session, rows):
        items = [_task(row) for row in rows]
        if not items:
            return items
        by_id = {row["id"]: row for row in items}
        chunks = (
            select(
                ChunkRow.notification_id,
                func.count().label("total_chunks"),
                func.count(ChunkRow.telegram_message_id).label("sent_chunks"),
            )
            .group_by(ChunkRow.notification_id)
            .subquery()
        )
        results = await session.execute(
            select(
                NotificationRow,
                func.coalesce(chunks.c.total_chunks, 0),
                func.coalesce(chunks.c.sent_chunks, 0),
            )
            .outerjoin(chunks, chunks.c.notification_id == NotificationRow.id)
            .where(NotificationRow.task_id.in_([row.id for row in rows]))
            .order_by(NotificationRow.ordinal)
        )
        for notification, total, sent in results:
            by_id[str(notification.task_id)]["notifications"].append(
                {
                    "id": str(notification.id),
                    "ordinal": notification.ordinal,
                    "status": notification.status,
                    "attempt_count": notification.attempt_count,
                    "sent_chunks": sent,
                    "total_chunks": total,
                }
            )
        return items

    async def conversation(self, user_id, chat_id, *, limit=50, offset=0):
        _page(limit, offset)
        predicate = (TaskRow.user_id == user_id, TaskRow.chat_id == chat_id)
        async with self._sessions() as session:
            total = await session.scalar(
                select(func.count()).select_from(TaskRow).where(*predicate)
            )
            rows = list(
                await session.scalars(
                    select(TaskRow)
                    .where(*predicate)
                    .order_by(TaskRow.created_at.desc(), TaskRow.id.desc())
                    .limit(limit)
                    .offset(offset)
                )
            )
            return {"total": total, "items": await self._tasks(session, list(reversed(rows)))}

    async def task(self, task_id: UUID):
        async with self._sessions() as session:
            row = await session.get(TaskRow, task_id)
            if row is None:
                return None
            task = (await self._tasks(session, [row]))[0]
            attempts = await session.scalars(
                select(AttemptRow)
                .where(AttemptRow.task_id == task_id)
                .order_by(AttemptRow.attempt_number)
            )
            outbox = await session.scalars(
                select(OutboxRow)
                .where(
                    or_(
                        OutboxRow.task_id == task_id,
                        OutboxRow.notification_id.in_(
                            select(NotificationRow.id).where(NotificationRow.task_id == task_id)
                        ),
                    )
                )
                .order_by(OutboxRow.available_at, OutboxRow.id)
            )
            return {
                "task": task,
                "attempts": [
                    {
                        "attempt_number": a.attempt_number,
                        "started_at": a.started_at,
                        "finished_at": a.finished_at,
                        "outcome": a.outcome,
                        "error_code": a.error_code,
                    }
                    for a in attempts
                ],
                "outbox": [
                    {
                        "id": str(o.id),
                        "message_id": str(o.id),
                        "event_type": o.payload.get("event_type"),
                        "task_id": str(o.task_id) if o.task_id else None,
                        "notification_id": str(o.notification_id) if o.notification_id else None,
                        "available_at": o.available_at,
                        "published_at": o.published_at,
                        "publication_attempts": o.publication_attempts,
                        "last_error": o.last_error,
                        "error_code": o.last_error,
                    }
                    for o in outbox
                ],
                "timeline": list(reversed(await _timeline(session, task_id=task_id))),
            }

    async def snapshot(self):
        async with self._sessions() as session:
            tasks = dict.fromkeys(TASK_STATUSES, 0)
            tasks.update(
                (
                    await session.execute(
                        select(TaskRow.status, func.count()).group_by(TaskRow.status)
                    )
                ).all()
            )
            notifications = dict.fromkeys(NOTIFICATION_STATUSES, 0)
            notifications.update(
                (
                    await session.execute(
                        select(NotificationRow.status, func.count()).group_by(
                            NotificationRow.status
                        )
                    )
                ).all()
            )
            owners = select(TaskRow.user_id, TaskRow.chat_id).distinct().subquery()
            conversations = await session.scalar(select(func.count()).select_from(owners))
            pending = await session.scalar(
                select(func.count()).select_from(OutboxRow).where(OutboxRow.published_at.is_(None))
            )
            cutoff = self._clock() - timedelta(seconds=self._stale_seconds)
            role_rows = await session.execute(
                select(
                    HeartbeatRow.role,
                    func.count().filter(HeartbeatRow.updated_at >= cutoff),
                    func.max(HeartbeatRow.updated_at),
                )
                .group_by(HeartbeatRow.role)
                .order_by(HeartbeatRow.role)
            )
            role_health = {
                role: {"role": role, "instances": 0, "last_seen": None, "healthy": False}
                for role in ("gateway", "dispatcher", "worker", "notifier")
            }
            for role, count, seen in role_rows:
                role_health[role] = {
                    "role": role,
                    "instances": count,
                    "last_seen": seen,
                    "healthy": count > 0,
                }
            roles = [role_health[role] for role in sorted(role_health)]
            recent_rows = list(
                await session.scalars(
                    select(TaskRow).order_by(TaskRow.created_at.desc(), TaskRow.id.desc()).limit(20)
                )
            )
            delivery = {}
            if recent_rows:
                for task_id, status in await session.execute(
                    select(NotificationRow.task_id, NotificationRow.status).where(
                        NotificationRow.task_id.in_([row.id for row in recent_rows])
                    )
                ):
                    delivery.setdefault(task_id, set()).add(status)
            recent = []
            for row in recent_rows:
                statuses = delivery.get(row.id, set())
                delivery_status = next(
                    (
                        s
                        for s in ("failed", "sending", "retry_scheduled", "pending", "delivered")
                        if s in statuses
                    ),
                    None,
                )
                recent.append(
                    {
                        "id": str(row.id),
                        "user_id": str(row.user_id),
                        "chat_id": str(row.chat_id),
                        "kind": row.kind,
                        "status": row.status,
                        "created_at": row.created_at,
                        "attempt_count": row.attempt_count,
                        "delivery_status": delivery_status,
                    }
                )
            return {
                "available": True,
                "error": None,
                "tasks": tasks,
                "notifications": notifications,
                "pending_outbox": pending,
                "totals": {
                    "tasks": sum(tasks.values()),
                    "conversations": conversations,
                    "completed": tasks["completed"],
                    "failed": tasks["failed"],
                },
                "roles": roles,
                "recent_tasks": recent,
                "events": await _timeline(session, limit=30),
            }
