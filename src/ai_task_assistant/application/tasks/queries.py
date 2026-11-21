"""Owned task and delivery queries."""

from dataclasses import dataclass
from uuid import UUID

from ai_task_assistant.application.ports.platform import UnitOfWorkFactory
from ai_task_assistant.domain.notifications import Notification
from ai_task_assistant.domain.tasks import Task


@dataclass(frozen=True, slots=True)
class TaskStatusView:
    task: Task
    notifications: tuple[Notification, ...]


class GetTaskStatus:
    def __init__(self, uow_factory: UnitOfWorkFactory) -> None:
        self.uow_factory = uow_factory

    async def execute(
        self,
        task_id: UUID,
        *,
        user_id: int,
        chat_id: int,
    ) -> TaskStatusView | None:
        async with self.uow_factory() as uow:
            task = await uow.tasks.get_owned(task_id, user_id=user_id, chat_id=chat_id)
            if task is None:
                return None
            notifications = await uow.notifications.for_task(task.id)
            return TaskStatusView(task=task, notifications=tuple(notifications))


class ListTaskHistory:
    def __init__(self, uow_factory: UnitOfWorkFactory) -> None:
        self.uow_factory = uow_factory

    async def execute(self, *, user_id: int, chat_id: int) -> list[Task]:
        async with self.uow_factory() as uow:
            return await uow.tasks.history(user_id=user_id, chat_id=chat_id, limit=10)
