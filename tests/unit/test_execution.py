import asyncio
from dataclasses import replace
from datetime import timedelta
from uuid import uuid4

import pytest

from ai_task_assistant.application.ports.ai import GeneratedText
from ai_task_assistant.application.ports.delivery import DeliveryDecision
from ai_task_assistant.application.tasks.execute import ExecuteTask
from ai_task_assistant.contracts.messages import FailureMessage, NotificationMessage, TaskMessage
from ai_task_assistant.domain.errors import PermanentProviderError, TransientProviderError
from ai_task_assistant.domain.tasks import TaskStatus
from tests.fakes.storage import MemoryStore, MemoryUnitOfWork


def envelope(task):
    return TaskMessage(
        message_id=uuid4(),
        correlation_id=task.id,
        created_at=task.created_at,
        task_id=task.id,
        task_kind=task.kind,
        dispatch_generation=task.dispatch_generation,
    )


class Handler:
    def __init__(self, store, *, error=None, block=False):
        self.store, self.error, self.block = store, error, block
        self.calls = []

    async def handle(self, text, *, config):
        assert next(iter(self.store.tasks.values())).status == TaskStatus.PROCESSING
        self.calls.append((text, config))
        if self.block:
            await asyncio.Event().wait()
        if self.error:
            raise self.error
        return GeneratedText("Stored answer")


async def test_execution_commits_claim_then_result_and_notification_before_ack(task):
    now = task.created_at + timedelta(seconds=1)
    store = MemoryStore(tasks={task.id: task})
    handler = Handler(store)
    worker = ExecuteTask(lambda: MemoryUnitOfWork(store), lambda kind: handler, clock=lambda: now)
    message = envelope(task)
    assert await worker(message) == DeliveryDecision.COMMITTED
    done = store.tasks[task.id]
    assert done.status == TaskStatus.COMPLETED and done.result_text == "Stored answer"
    assert done.attempt_count == 1
    (reply,) = store.notifications.values()
    assert reply.task_id == task.id and "Stored answer" in reply.text and str(task.id) in reply.text
    (send,) = (m for m, _ in store.outbox.values())
    assert isinstance(send, NotificationMessage) and send.notification_id == reply.id
    assert await worker(message) == DeliveryDecision.COMMITTED
    assert len(handler.calls) == 1 and len(store.notifications) == len(store.outbox) == 1
    config = handler.calls[0][1]
    assert config.model_id == task.model_id and config.prompt_version == task.prompt_version


@pytest.mark.parametrize(
    "error,expected",
    [
        (TransientProviderError("private provider details"), TaskStatus.RETRY_SCHEDULED),
        (PermanentProviderError("private provider details"), TaskStatus.FAILED),
    ],
)
async def test_execution_errors_save_retry_or_terminal_failure(task, error, expected):
    now = task.created_at + timedelta(seconds=1)
    store = MemoryStore(tasks={task.id: task})
    handler = Handler(store, error=error)
    worker = ExecuteTask(
        lambda: MemoryUnitOfWork(store), lambda kind: handler, clock=lambda: now, jitter=lambda: 0
    )
    assert await worker(envelope(task)) == DeliveryDecision.COMMITTED
    saved = store.tasks[task.id]
    assert saved.status == expected
    assert "private" not in (saved.error_code or "")
    if expected == TaskStatus.RETRY_SCHEDULED:
        message, due = next(iter(store.outbox.values()))
        assert isinstance(message, TaskMessage)
        assert message.dispatch_generation == 1 and due == now + timedelta(seconds=5)
        assert not store.notifications
    else:
        assert any(isinstance(m, FailureMessage) for m, _ in store.outbox.values())
        assert len(store.notifications) == 1
        assert all("private" not in n.text for n in store.notifications.values())


async def test_attempt_exhaustion_and_task_deadline_stop_ai_retries(task):
    for candidate, now in [
        (replace(task, attempt_count=2), task.created_at + timedelta(seconds=1)),
        (task, task.created_at + timedelta(hours=2)),
    ]:
        store = MemoryStore(tasks={task.id: candidate})
        handler = Handler(store, error=TransientProviderError("outage"))
        worker = ExecuteTask(
            lambda store=store: MemoryUnitOfWork(store),
            lambda kind, handler=handler: handler,
            clock=lambda now=now: now,
        )
        assert await worker(envelope(candidate)) == DeliveryDecision.COMMITTED
        assert store.tasks[task.id].status == TaskStatus.FAILED
        assert len(handler.calls) == (1 if candidate.attempt_count else 0)


async def test_timeout_is_bounded_and_schedules_retry(task):
    now = task.created_at + timedelta(seconds=1)
    store = MemoryStore(tasks={task.id: task})
    handler = Handler(store, block=True)
    worker = ExecuteTask(
        lambda: MemoryUnitOfWork(store),
        lambda kind: handler,
        clock=lambda: now,
        timeout_seconds=0.01,
    )
    assert await worker(envelope(task)) == DeliveryDecision.COMMITTED
    assert store.tasks[task.id].status == TaskStatus.RETRY_SCHEDULED


async def test_failed_result_transaction_keeps_claim_recoverable(task, monkeypatch):
    now = task.created_at + timedelta(seconds=1)
    store = MemoryStore(tasks={task.id: task})
    handler = Handler(store)
    original = MemoryUnitOfWork.commit
    commits = 0

    async def fail_second(self):
        nonlocal commits
        commits += 1
        if commits == 2:
            raise RuntimeError("database unavailable")
        await original(self)

    monkeypatch.setattr(MemoryUnitOfWork, "commit", fail_second)
    worker = ExecuteTask(lambda: MemoryUnitOfWork(store), lambda kind: handler, clock=lambda: now)
    with pytest.raises(RuntimeError):
        await worker(envelope(task))
    assert store.tasks[task.id].status == TaskStatus.PROCESSING
    assert not store.notifications and not store.outbox


async def test_unknown_task_and_future_generation_are_not_acknowledged(task):
    store = MemoryStore()
    handler = Handler(store)
    worker = ExecuteTask(lambda: MemoryUnitOfWork(store), lambda kind: handler)
    assert await worker(envelope(task)) == DeliveryDecision.RETRY_LATER
    store.tasks[task.id] = task
    assert (
        await worker(envelope(replace(task, dispatch_generation=1))) == DeliveryDecision.RETRY_LATER
    )
    assert not handler.calls


async def test_worker_keeps_first_claim_budget_when_configuration_changes(task, now):
    from ai_task_assistant.application.policies.retry import RetryPolicy

    store = MemoryStore(tasks={task.id: task})
    async with MemoryUnitOfWork(store) as uow:
        claimed = await uow.tasks.claim(
            task.id, generation=0, now=now, lease_seconds=90, max_attempts=3
        )
        retried = claimed.schedule_retry(token=claimed.lease_token, now=now, max_attempts=3)
        await uow.tasks.save_claimed(retried, token=claimed.lease_token, now=now)
        await uow.commit()
    handler = Handler(store, error=TransientProviderError("temporary"))
    worker = ExecuteTask(
        lambda: MemoryUnitOfWork(store),
        lambda kind: handler,
        clock=lambda: now,
        retry=RetryPolicy(max_attempts=2, delays=(5,)),
    )
    await worker(envelope(retried))
    assert store.tasks[task.id].status == TaskStatus.RETRY_SCHEDULED
    assert store.tasks[task.id].attempt_count == 2


async def test_slow_claim_commit_cannot_start_ai_after_lease_expiry(task, now, monkeypatch):
    store = MemoryStore(tasks={task.id: task})
    clock = [now]
    original = MemoryUnitOfWork.commit

    async def slow_commit(self):
        await original(self)
        clock[0] += timedelta(seconds=91)

    monkeypatch.setattr(MemoryUnitOfWork, "commit", slow_commit)
    handler = Handler(store)
    worker = ExecuteTask(
        lambda: MemoryUnitOfWork(store), lambda kind: handler, clock=lambda: clock[0]
    )
    assert await worker(envelope(task)) == DeliveryDecision.RETRY_LATER
    assert not handler.calls
