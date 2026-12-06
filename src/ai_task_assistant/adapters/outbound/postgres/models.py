"""PostgreSQL persistence models; domain snapshots never depend on these classes."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Text,
    UniqueConstraint,
)
from sqlalchemy import text as sql_text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class TaskRow(Base):
    __tablename__ = "tasks"
    __table_args__ = (
        CheckConstraint(
            "status IN ('queued','processing','retry_scheduled','completed','failed')",
            name="task_status",
        ),
        CheckConstraint(
            "kind IN ('ask','summarize','news','order','payment','warranty')",
            name="task_kind",
        ),
        CheckConstraint("attempt_count >= 0 AND dispatch_generation >= 0", name="task_counters"),
        CheckConstraint("attempt_limit IS NULL OR attempt_limit > 0", name="task_budget"),
        CheckConstraint("length(trim(input_text)) > 0", name="task_input"),
        CheckConstraint(
            "(status = 'processing' AND lease_token IS NOT NULL AND lease_until IS NOT NULL) OR "
            "(status <> 'processing' AND lease_token IS NULL AND lease_until IS NULL)",
            name="task_lease",
        ),
        CheckConstraint(
            "status <> 'completed' OR (result_text IS NOT NULL AND length(trim(result_text)) > 0)",
            name="task_result",
        ),
        Index("ix_tasks_owner_history", "user_id", "chat_id", "created_at", "id"),
        Index(
            "ix_tasks_expired", "lease_until", postgresql_where=sql_text("status = 'processing'")
        ),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(BigInteger)
    chat_id: Mapped[int] = mapped_column(BigInteger)
    kind: Mapped[str] = mapped_column(Text)
    input_text: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    model_id: Mapped[str] = mapped_column(Text)
    prompt_version: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text)
    dispatch_generation: Mapped[int] = mapped_column(default=0)
    attempt_count: Mapped[int] = mapped_column(default=0)
    attempt_limit: Mapped[int | None]
    available_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    lease_token: Mapped[UUID | None]
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    result_text: Mapped[str | None] = mapped_column(Text)
    error_code: Mapped[str | None] = mapped_column(Text)


class UpdateRow(Base):
    __tablename__ = "processed_updates"
    bot_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    update_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    task_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("tasks.id", deferrable=True, initially="DEFERRED")
    )
    processed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=sql_text("CURRENT_TIMESTAMP")
    )


class AttemptRow(Base):
    __tablename__ = "task_attempts"
    __table_args__ = (CheckConstraint("attempt_number > 0", name="attempt_positive"),)
    task_id: Mapped[UUID] = mapped_column(ForeignKey("tasks.id"), primary_key=True)
    attempt_number: Mapped[int] = mapped_column(primary_key=True)
    lease_token: Mapped[UUID]
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    outcome: Mapped[str] = mapped_column(Text, default="processing")
    error_code: Mapped[str | None] = mapped_column(Text)


class NotificationRow(Base):
    __tablename__ = "notifications"
    __table_args__ = (
        UniqueConstraint("task_id", "ordinal", name="uq_notification_task_ordinal"),
        CheckConstraint(
            "ordinal >= 0 AND attempt_count >= 0 AND dispatch_generation >= 0",
            name="notification_counters",
        ),
        CheckConstraint("attempt_limit IS NULL OR attempt_limit > 0", name="notification_budget"),
        CheckConstraint("length(trim(text)) > 0", name="notification_text"),
        CheckConstraint(
            "status IN ('pending','sending','retry_scheduled','delivered','failed')",
            name="notification_status",
        ),
        CheckConstraint(
            "(status = 'sending' AND lease_token IS NOT NULL AND lease_until IS NOT NULL) OR "
            "(status <> 'sending' AND lease_token IS NULL AND lease_until IS NULL)",
            name="notification_lease",
        ),
        Index(
            "ix_notifications_expired",
            "lease_until",
            postgresql_where=sql_text("status = 'sending'"),
        ),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True)
    task_id: Mapped[UUID | None] = mapped_column(ForeignKey("tasks.id"))
    chat_id: Mapped[int] = mapped_column(BigInteger)
    text: Mapped[str] = mapped_column(Text)
    ordinal: Mapped[int]
    status: Mapped[str] = mapped_column(Text)
    dispatch_generation: Mapped[int] = mapped_column(default=0)
    attempt_count: Mapped[int] = mapped_column(default=0)
    attempt_limit: Mapped[int | None]
    available_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=sql_text("CURRENT_TIMESTAMP")
    )
    lease_token: Mapped[UUID | None]
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ChunkRow(Base):
    __tablename__ = "notification_chunks"
    __table_args__ = (CheckConstraint("chunk_index >= 0", name="chunk_index_positive"),)
    notification_id: Mapped[UUID] = mapped_column(ForeignKey("notifications.id"), primary_key=True)
    chunk_index: Mapped[int] = mapped_column(primary_key=True)
    text: Mapped[str] = mapped_column(Text)
    telegram_message_id: Mapped[int | None] = mapped_column(BigInteger)


class OutboxRow(Base):
    __tablename__ = "outbox"
    __table_args__ = (
        CheckConstraint("publication_attempts >= 0", name="outbox_attempts"),
        CheckConstraint("(lease_token IS NULL) = (lease_until IS NULL)", name="outbox_lease"),
        Index(
            "ix_outbox_due", "available_at", "id", postgresql_where=sql_text("published_at IS NULL")
        ),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True)
    task_id: Mapped[UUID | None] = mapped_column(ForeignKey("tasks.id"))
    notification_id: Mapped[UUID | None] = mapped_column(ForeignKey("notifications.id"))
    payload: Mapped[dict] = mapped_column(JSONB)
    available_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    lease_token: Mapped[UUID | None]
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    publication_attempts: Mapped[int] = mapped_column(default=0)
    last_error: Mapped[str | None] = mapped_column(Text)


class HeartbeatRow(Base):
    __tablename__ = "role_heartbeats"
    instance_id: Mapped[UUID] = mapped_column(primary_key=True)
    role: Mapped[str] = mapped_column(Text)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class RateGateRow(Base):
    __tablename__ = "rate_gates"
    key: Mapped[str] = mapped_column(Text, primary_key=True)
    next_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
