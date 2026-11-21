"""Atomic admission through the existing platform interfaces."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID, uuid4

from ai_task_assistant.application.ports.platform import UnitOfWorkFactory
from ai_task_assistant.contracts.messages import NotificationMessage, TaskMessage
from ai_task_assistant.domain.notifications import Notification
from ai_task_assistant.domain.tasks import Task, TaskKind


def utcnow() -> datetime:
    return datetime.now(UTC)


@dataclass(frozen=True, slots=True)
class AdmissionResult:
    task_id: UUID | None
    duplicate: bool


class SubmitTask:
    def __init__(
        self,
        uow_factory: UnitOfWorkFactory,
        *,
        clock: Callable[[], datetime] = utcnow,
        model_id: str = "fake-v1",
        prompt_version: str = "v1",
        max_input_chars: int = 12000,
    ) -> None:
        if max_input_chars <= 0 or not model_id.strip() or not prompt_version.strip():
            raise ValueError("Positive input limit and nonempty model/prompt version are required")
        self.uow_factory = uow_factory
        self.clock = clock
        self.model_id = model_id
        self.prompt_version = prompt_version
        self.max_input_chars = max_input_chars

    async def execute(
        self,
        *,
        bot_id: int,
        update_id: int,
        user_id: int,
        chat_id: int,
        kind: TaskKind,
        input_text: str,
    ) -> AdmissionResult:
        """Return only after admission commits, or an existing reservation is found.

        Intake must derive identity from Telegram and enforce private-chat policy.
        Validation failures are left for intake to admit as deduplicated explanations.
        """
        if not input_text.strip() or len(input_text) > self.max_input_chars:
            raise ValueError("Task input must contain text within the configured input limit")
        now = self.clock()
        task = Task(
            id=uuid4(),
            user_id=user_id,
            chat_id=chat_id,
            kind=TaskKind(kind),
            input_text=input_text,
            created_at=now,
            model_id=self.model_id,
            prompt_version=self.prompt_version,
        )
        async with self.uow_factory() as uow:
            reserved = await uow.updates.reserve(
                bot_id=bot_id,
                update_id=update_id,
                task_id=task.id,
            )
            if not reserved:
                original = await uow.updates.find(bot_id=bot_id, update_id=update_id)
                await uow.rollback()
                return AdmissionResult(task_id=original, duplicate=True)
            await uow.tasks.add(task)
            accepted = Notification(
                id=uuid4(),
                task_id=task.id,
                chat_id=chat_id,
                text=f"Task {task.id} accepted ({task.kind.value}).",
                ordinal=0,
            )
            await uow.notifications.add(accepted)
            await uow.outbox.add(
                TaskMessage(
                    message_id=uuid4(),
                    correlation_id=task.id,
                    created_at=now,
                    task_id=task.id,
                    task_kind=task.kind,
                ),
                available_at=now,
            )
            await uow.outbox.add(
                NotificationMessage(
                    message_id=uuid4(),
                    correlation_id=task.id,
                    created_at=now,
                    notification_id=accepted.id,
                ),
                available_at=now,
            )
            await uow.commit()
        return AdmissionResult(task_id=task.id, duplicate=False)
