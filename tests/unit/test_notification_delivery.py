from dataclasses import replace
from datetime import timedelta
from uuid import uuid4

from ai_task_assistant.adapters.outbound.telegram.chunking import split_text
from ai_task_assistant.application.notifications.deliver import DeliverNotification
from ai_task_assistant.application.ports.delivery import DeliveryDecision
from ai_task_assistant.contracts.messages import NotificationMessage
from ai_task_assistant.domain.errors import PermanentProviderError, TransientProviderError
from ai_task_assistant.domain.notifications import Notification, NotificationStatus
from tests.fakes.storage import MemoryStore, MemoryUnitOfWork


def message(reply, now):
    return NotificationMessage(
        message_id=uuid4(),
        correlation_id=reply.task_id or reply.id,
        created_at=now,
        notification_id=reply.id,
        dispatch_generation=reply.dispatch_generation,
    )


class Sender:
    def __init__(self, store, failure=None):
        self.store, self.failure = store, failure
        self.calls = []

    async def send_text(self, *, chat_id, text):
        assert any(
            n.status == NotificationStatus.SENDING for n in self.store.notifications.values()
        )
        self.calls.append(text)
        if self.failure and len(self.calls) == 2:
            raise self.failure
        return len(self.calls) + 100


async def test_notifier_preserves_known_chunks_across_failed_send_retry(now):
    reply = Notification(id=uuid4(), task_id=None, chat_id=202, text="abcdefghij", ordinal=0)
    store = MemoryStore(notifications={reply.id: reply})
    sender = Sender(store, TransientProviderError("private details", retry_after=12))
    clock = [now]

    async def sleep(seconds):
        clock[0] += timedelta(seconds=seconds)

    notifier = DeliverNotification(
        lambda: MemoryUnitOfWork(store),
        sender,
        lambda text: split_text(text, max_units=4),
        clock=lambda: clock[0],
        sleep=sleep,
        jitter=lambda: 0,
    )
    assert await notifier(message(reply, now)) == DeliveryDecision.COMMITTED
    retried = store.notifications[reply.id]
    assert retried.status == NotificationStatus.RETRY_SCHEDULED
    retry, due = next(iter(store.outbox.values()))
    assert retry.dispatch_generation == 1
    assert due >= now + timedelta(seconds=12)
    async with MemoryUnitOfWork(store) as uow:
        chunks = await uow.notifications.chunks(reply.id)
    assert chunks[0].telegram_message_id == 101 and chunks[1].telegram_message_id is None
    sender.failure = None
    clock[0] = due
    assert await notifier(retry) == DeliveryDecision.COMMITTED
    assert store.notifications[reply.id].status == NotificationStatus.DELIVERED
    assert sender.calls == ["abcd", "efgh", "efgh", "ij"]
    assert await notifier(retry) == DeliveryDecision.COMMITTED
    assert len(sender.calls) == 4


async def test_final_reply_waits_for_accepted_reply_to_settle(task, now):
    accepted = Notification(id=uuid4(), task_id=task.id, chat_id=202, text="Accepted", ordinal=0)
    final = replace(accepted, id=uuid4(), text="Final answer", ordinal=1)
    store = MemoryStore(
        tasks={task.id: task}, notifications={accepted.id: accepted, final.id: final}
    )
    sender = Sender(store)
    clock = [now]

    async def sleep(seconds):
        clock[0] += timedelta(seconds=seconds)

    notifier = DeliverNotification(
        lambda: MemoryUnitOfWork(store), sender, split_text, clock=lambda: clock[0], sleep=sleep
    )
    assert await notifier(message(final, now)) == DeliveryDecision.RETRY_LATER
    assert not sender.calls
    assert await notifier(message(accepted, now)) == DeliveryDecision.COMMITTED
    assert await notifier(message(final, now)) == DeliveryDecision.COMMITTED
    assert sender.calls == ["Accepted", "Final answer"]


async def test_permanent_send_failure_does_not_change_completed_task(task, now):
    from ai_task_assistant.domain.tasks import TaskStatus

    completed = replace(task, status=TaskStatus.COMPLETED, result_text="Saved")
    reply = Notification(id=uuid4(), task_id=task.id, chat_id=202, text="abcdefgh", ordinal=0)
    store = MemoryStore(tasks={task.id: completed}, notifications={reply.id: reply})
    sender = Sender(store, PermanentProviderError("blocked recipient"))
    clock = [now]

    async def sleep(seconds):
        clock[0] += timedelta(seconds=seconds)

    notifier = DeliverNotification(
        lambda: MemoryUnitOfWork(store),
        sender,
        lambda text: split_text(text, max_units=4),
        clock=lambda: clock[0],
        sleep=sleep,
    )
    assert await notifier(message(reply, now)) == DeliveryDecision.COMMITTED
    assert store.notifications[reply.id].status == NotificationStatus.FAILED
    assert store.tasks[task.id] == completed


async def test_notifier_keeps_first_claim_budget_after_configuration_changes(now):
    from ai_task_assistant.application.policies.retry import RetryPolicy

    reply = Notification(id=uuid4(), task_id=None, chat_id=202, text="abcdefgh", ordinal=0)
    store = MemoryStore(notifications={reply.id: reply})
    async with MemoryUnitOfWork(store) as uow:
        claimed = await uow.notifications.claim(
            reply.id, generation=0, now=now, lease_seconds=90, max_attempts=3
        )
        retried = claimed.schedule_retry(token=claimed.lease_token, now=now, max_attempts=3)
        await uow.notifications.save_claimed(retried, token=claimed.lease_token, now=now)
        await uow.commit()
    sender = Sender(store, TransientProviderError("temporary"))
    clock = [now]

    async def sleep(seconds):
        clock[0] += timedelta(seconds=seconds)

    notifier = DeliverNotification(
        lambda: MemoryUnitOfWork(store),
        sender,
        lambda text: split_text(text, max_units=4),
        clock=lambda: clock[0],
        sleep=sleep,
        retry=RetryPolicy(max_attempts=2, delays=(5,)),
    )
    await notifier(message(retried, now))
    assert store.notifications[reply.id].status == NotificationStatus.RETRY_SCHEDULED
    assert store.notifications[reply.id].attempt_count == 2
