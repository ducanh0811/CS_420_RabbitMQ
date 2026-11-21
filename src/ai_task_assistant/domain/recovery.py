"""Shared expired-lease transitions, used only after an atomic persistence claim."""

from dataclasses import replace
from datetime import datetime

from ai_task_assistant.domain.errors import InvalidTransition
from ai_task_assistant.domain.notifications import Notification, NotificationStatus
from ai_task_assistant.domain.tasks import Task, TaskStatus, require_aware


def recover_task(task: Task, *, now: datetime, max_attempts: int) -> Task:
    require_aware(now)
    if max_attempts <= 0:
        raise ValueError("Attempt budget must be positive")
    if task.status != TaskStatus.PROCESSING or task.lease_until is None or task.lease_until > now:
        raise InvalidTransition("Only an expired processing lease can be recovered")
    if task.attempt_count >= (task.attempt_limit or max_attempts):
        return replace(
            task,
            status=TaskStatus.FAILED,
            error_code="processing_lease_expired",
            lease_token=None,
            lease_until=None,
        )
    return replace(
        task,
        status=TaskStatus.RETRY_SCHEDULED,
        dispatch_generation=task.dispatch_generation + 1,
        lease_token=None,
        lease_until=None,
    )


def recover_notification(
    notification: Notification, *, now: datetime, max_attempts: int, all_chunks_sent: bool = False
) -> Notification:
    require_aware(now)
    if max_attempts <= 0:
        raise ValueError("Attempt budget must be positive")
    if (
        notification.status != NotificationStatus.SENDING
        or notification.lease_until is None
        or notification.lease_until > now
    ):
        raise InvalidTransition("Only an expired sending lease can be recovered")
    if all_chunks_sent:
        return replace(
            notification, status=NotificationStatus.DELIVERED, lease_token=None, lease_until=None
        )
    if notification.attempt_count >= (notification.attempt_limit or max_attempts):
        return replace(
            notification, status=NotificationStatus.FAILED, lease_token=None, lease_until=None
        )
    return replace(
        notification,
        status=NotificationStatus.RETRY_SCHEDULED,
        dispatch_generation=notification.dispatch_generation + 1,
        lease_token=None,
        lease_until=None,
    )
