"""Recover abandoned work and commit the next dispatch intents atomically."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import uuid4

from ai_task_assistant.application.outbox.dispatcher import utcnow
from ai_task_assistant.application.ports.platform import UnitOfWorkFactory
from ai_task_assistant.contracts.messages import FailureMessage, NotificationMessage, TaskMessage
from ai_task_assistant.domain.notifications import Notification, NotificationStatus
from ai_task_assistant.domain.tasks import TaskStatus


@dataclass(frozen=True, slots=True)
class RecoveryReport:
    tasks_retried: int = 0
    tasks_failed: int = 0
    notifications_retried: int = 0
    notifications_failed: int = 0
    notifications_delivered: int = 0


class LeaseRecovery:
    def __init__(
        self,
        uow_factory: UnitOfWorkFactory,
        *,
        clock: Callable[[], datetime] = utcnow,
        max_attempts: int = 3,
        retry_seconds: float = 5,
        batch_size: int = 100,
    ):
        if max_attempts <= 0 or retry_seconds < 0 or not 1 <= batch_size <= 1000:
            raise ValueError("Invalid recovery bounds")
        self.uow_factory, self.clock = uow_factory, clock
        self.max_attempts, self.retry_seconds, self.batch_size = (
            max_attempts,
            retry_seconds,
            batch_size,
        )

    async def recover_once(self) -> RecoveryReport:
        now = self.clock()
        due = now + timedelta(seconds=self.retry_seconds)
        tasks_retried = tasks_failed = notifications_retried = notifications_failed = (
            notifications_delivered
        ) = 0
        async with self.uow_factory() as uow:
            tasks = await uow.tasks.recover_expired(
                now=now, available_at=due, max_attempts=self.max_attempts, limit=self.batch_size
            )
            for task in tasks:
                if task.status == TaskStatus.RETRY_SCHEDULED:
                    await uow.outbox.add(
                        TaskMessage(
                            message_id=uuid4(),
                            correlation_id=task.id,
                            created_at=now,
                            task_id=task.id,
                            task_kind=task.kind,
                            dispatch_generation=task.dispatch_generation,
                        ),
                        available_at=due,
                    )
                    tasks_retried += 1
                else:
                    await uow.outbox.add(
                        FailureMessage(
                            message_id=uuid4(),
                            correlation_id=task.id,
                            created_at=now,
                            task_id=task.id,
                            error_code=task.error_code,
                        ),
                        available_at=now,
                    )
                    existing = await uow.notifications.for_task(task.id)
                    notification = Notification(
                        id=uuid4(),
                        task_id=task.id,
                        chat_id=task.chat_id,
                        text=f"Task {task.id} failed after its processing lease expired.",
                        ordinal=max((n.ordinal for n in existing), default=-1) + 1,
                    )
                    await uow.notifications.add(notification)
                    await uow.outbox.add(
                        NotificationMessage(
                            message_id=uuid4(),
                            correlation_id=task.id,
                            created_at=now,
                            notification_id=notification.id,
                        ),
                        available_at=now,
                    )
                    tasks_failed += 1
            notifications = await uow.notifications.recover_expired(
                now=now, available_at=due, max_attempts=self.max_attempts, limit=self.batch_size
            )
            for notification in notifications:
                if notification.status == NotificationStatus.RETRY_SCHEDULED:
                    await uow.outbox.add(
                        NotificationMessage(
                            message_id=uuid4(),
                            correlation_id=notification.task_id or notification.id,
                            created_at=now,
                            notification_id=notification.id,
                            dispatch_generation=notification.dispatch_generation,
                        ),
                        available_at=due,
                    )
                    notifications_retried += 1
                elif notification.status == NotificationStatus.DELIVERED:
                    notifications_delivered += 1
                else:
                    notifications_failed += 1
            await uow.commit()
        return RecoveryReport(
            tasks_retried,
            tasks_failed,
            notifications_retried,
            notifications_failed,
            notifications_delivered,
        )
