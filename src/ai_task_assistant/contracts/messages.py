"""Reference-only broker messages. Prompt/result text stays in PostgreSQL."""

from typing import Annotated, Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StrictInt, TypeAdapter

from ai_task_assistant.domain.tasks import TaskKind


class Envelope(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: Annotated[StrictInt, Field(ge=1, le=1)] = 1
    message_id: UUID
    correlation_id: UUID
    created_at: AwareDatetime


class TaskMessage(Envelope):
    event_type: Literal["task.execute"] = "task.execute"
    task_id: UUID
    task_kind: TaskKind
    dispatch_generation: Annotated[StrictInt, Field(ge=0)] = 0

    @property
    def routing_key(self) -> str:
        return f"task.{self.task_kind.value}.v1"


class NotificationMessage(Envelope):
    event_type: Literal["notification.send"] = "notification.send"
    notification_id: UUID
    dispatch_generation: Annotated[StrictInt, Field(ge=0)] = 0

    @property
    def routing_key(self) -> str:
        return "telegram.send.v1"


class FailureMessage(Envelope):
    event_type: Literal["task.failed"] = "task.failed"
    task_id: UUID
    error_code: str = Field(min_length=1, max_length=100)

    @property
    def routing_key(self) -> str:
        return "task.failed.v1"


type BrokerMessage = TaskMessage | NotificationMessage | FailureMessage
_parser = TypeAdapter(Annotated[BrokerMessage, Field(discriminator="event_type")])


def parse_message(body: bytes | str) -> BrokerMessage:
    """Raise ValidationError for malformed, unknown, or unsupported-version messages."""
    return _parser.validate_json(body)
