"""Offline orchestration scenarios; memory snapshots establish no SQL guarantees."""

import asyncio
from collections import deque
from datetime import UTC, datetime, timedelta

import pytest

from ai_task_assistant.adapters.inbound.telegram.gateway import TelegramGateway
from ai_task_assistant.adapters.outbound.llm.fake import FakeLanguageModel
from ai_task_assistant.adapters.outbound.telegram.chunking import split_text
from ai_task_assistant.application.notifications.deliver import DeliverNotification
from ai_task_assistant.application.outbox.dispatcher import Dispatcher
from ai_task_assistant.application.policies.retry import RetryPolicy
from ai_task_assistant.application.ports.ai import GeneratedText
from ai_task_assistant.application.ports.delivery import DeliveryDecision
from ai_task_assistant.application.tasks.execute import ExecuteTask
from ai_task_assistant.application.tasks.submit import SubmitTask
from ai_task_assistant.bootstrap.container import build_demo_registry
from ai_task_assistant.contracts.messages import NotificationMessage, TaskMessage
from ai_task_assistant.domain.errors import PermanentProviderError, TransientProviderError
from ai_task_assistant.domain.notifications import NotificationStatus
from ai_task_assistant.domain.tasks import TaskStatus
from tests.fakes.storage import MemoryStore, MemoryUnitOfWork
from tests.fakes.telegram import FakeTelegramSender

pytestmark = pytest.mark.e2e


def incoming(command, *, update_id=1, user_id=101, chat_id=202):
    return {
        "update_id": update_id,
        "message": {
            "from": {"id": user_id},
            "chat": {"id": chat_id, "type": "private"},
            "text": command,
        },
    }


class Clock:
    def __init__(self):
        self.now = datetime(2026, 11, 21, tzinfo=UTC)

    def __call__(self):
        return self.now

    async def sleep(self, seconds):
        self.now += timedelta(seconds=seconds)


class PlannedModel:
    def __init__(self, outcomes):
        self.outcomes = deque(outcomes)
        self.calls = []

    async def generate(self, *, prompt, config):
        self.calls.append((prompt, config))
        outcome = self.outcomes.popleft()
        if outcome == "timeout":
            await asyncio.Event().wait()
        if isinstance(outcome, Exception):
            raise outcome
        return GeneratedText(text=outcome)


class Workflow:
    def __init__(self, model, *, sender=None, timeout=1):
        self.store = MemoryStore()
        self.clock = Clock()
        self.model = model
        self.sender = sender or FakeTelegramSender()
        self.pending = []
        policy = RetryPolicy(max_attempts=2, delays=(5,))
        self.gateway = TelegramGateway(
            self.uow,
            bot_id=11,
            bot_username="assistant",
            submit=SubmitTask(self.uow, clock=self.clock),
            clock=self.clock,
        )
        self.worker = ExecuteTask(
            self.uow,
            build_demo_registry(model).get,
            clock=self.clock,
            retry=policy,
            jitter=lambda: 0,
            timeout_seconds=timeout,
        )
        self.notifier = DeliverNotification(
            self.uow,
            self.sender,
            split_text,
            clock=self.clock,
            sleep=self.clock.sleep,
            retry=policy,
            jitter=lambda: 0,
        )
        self.dispatcher = Dispatcher(self.uow, self, clock=self.clock)

    def uow(self):
        return MemoryUnitOfWork(self.store)

    async def publish(self, message):
        self.pending.append(message)

    async def pump(self):
        """Publish due intents and invoke callers, retaining uncommitted deliveries."""
        await self.dispatcher.dispatch_once()
        batch, self.pending = self.pending, []
        for message in batch:
            if isinstance(message, TaskMessage):
                result = await self.worker(message)
            elif isinstance(message, NotificationMessage):
                result = await self.notifier(message)
            else:
                continue
            if result is DeliveryDecision.RETRY_LATER:
                self.pending.append(message)

    @property
    def task(self):
        return next(iter(self.store.tasks.values()))

    def task_messages(self):
        return [m for m, _ in self.store.outbox.values() if isinstance(m, TaskMessage)]


@pytest.mark.parametrize("command", ["ask", "summarize"])
async def test_complete_commands_deduplicate_and_report_owned_status_and_history(command):
    flow = Workflow(FakeLanguageModel("saved answer"))
    update = incoming(f"/{command}@assistant What is a queue?")
    await flow.gateway.handle(update)
    await flow.gateway.handle(update)
    assert len(flow.store.tasks) == len(flow.store.updates) == 1
    assert len(flow.store.outbox) == 2
    await flow.pump()
    await flow.pump()
    assert flow.task.status is TaskStatus.COMPLETED
    assert flow.task.result_text == "saved answer"
    assert len(flow.model.calls) == 1
    assert len(flow.store.notifications) == 2
    assert all(n.status is NotificationStatus.DELIVERED for n in flow.store.notifications.values())
    assert "accepted" in flow.sender.sent[0].text
    assert "saved answer" in flow.sender.sent[1].text
    assert all(c.telegram_message_id for cs in flow.store.notification_chunks.values() for c in cs)
    assert await flow.worker(flow.task_messages()[0]) is DeliveryDecision.COMMITTED
    assert len(flow.model.calls) == 1
    await flow.gateway.handle(incoming(f"/status {flow.task.id}", update_id=2))
    assert "completed" in list(flow.store.notifications.values())[-1].text
    assert "delivered" in list(flow.store.notifications.values())[-1].text
    await flow.gateway.handle(incoming("/history", update_id=3))
    assert str(flow.task.id) in list(flow.store.notifications.values())[-1].text
    await flow.gateway.handle(incoming(f"/status {flow.task.id}", update_id=4, user_id=999))
    assert list(flow.store.notifications.values())[-1].text == "Task not found."
    await flow.gateway.handle(incoming("/history", update_id=5, chat_id=999))
    assert list(flow.store.notifications.values())[-1].text == "No tasks yet."


@pytest.mark.parametrize("first", [TransientProviderError("busy"), "timeout"])
async def test_temporary_ai_error_or_timeout_retries_only_when_due_then_succeeds(first):
    flow = Workflow(PlannedModel([first, "recovered answer"]), timeout=0.01)
    await flow.gateway.handle(incoming("/ask retry me"))
    await flow.pump()
    assert flow.task.status is TaskStatus.RETRY_SCHEDULED
    assert flow.task.attempt_count == 1
    assert len(flow.store.notifications) == 1
    await flow.pump()
    assert len(flow.model.calls) == 1
    await flow.clock.sleep(5)
    await flow.pump()
    await flow.pump()
    assert flow.task.status is TaskStatus.COMPLETED
    assert flow.task.attempt_count == len(flow.model.calls) == 2
    assert len(flow.sender.sent) == 2
    assert [a.outcome for a in flow.store.task_attempts.values()] == [
        "retry_scheduled",
        "completed",
    ]


@pytest.mark.parametrize(
    "errors,attempts,code",
    [
        ([PermanentProviderError("bad")], 1, "ai_failed"),
        (
            [TransientProviderError("busy"), TransientProviderError("busy")],
            2,
            "ai_transient_exhausted",
        ),
    ],
)
async def test_permanent_and_exhausted_ai_failures_emit_one_final_reply(errors, attempts, code):
    flow = Workflow(PlannedModel(errors))
    await flow.gateway.handle(incoming("/summarize failure"))
    await flow.pump()
    await flow.clock.sleep(5)
    await flow.pump()
    await flow.pump()
    assert flow.task.status is TaskStatus.FAILED
    assert flow.task.error_code == code
    assert flow.task.attempt_count == len(flow.model.calls) == attempts
    assert len(flow.store.notifications) == 2
    assert len(flow.sender.sent) == 2
    assert code in flow.sender.sent[-1].text
    assert await flow.worker(flow.task_messages()[0]) is DeliveryDecision.COMMITTED
    assert len(flow.model.calls) == attempts


async def test_failed_second_chunk_retries_saved_reply_without_recomputing_or_resending_first():
    sender = FakeTelegramSender(outcomes=[None, None, TransientProviderError("telegram_busy")])
    flow = Workflow(FakeLanguageModel("long response " * 700), sender=sender)
    await flow.gateway.handle(incoming("/ask long answer"))
    await flow.pump()
    await flow.pump()
    final = max(flow.store.notifications.values(), key=lambda n: n.ordinal)
    assert final.status is NotificationStatus.RETRY_SCHEDULED
    saved = flow.store.notification_chunks[final.id]
    assert saved[0].telegram_message_id is not None
    assert saved[1].telegram_message_id is None
    first_text = saved[0].text
    await flow.clock.sleep(5)
    await flow.pump()
    assert flow.store.notifications[final.id].status is NotificationStatus.DELIVERED
    assert len(flow.model.calls) == 1
    assert sum(text == first_text for _, text in sender.calls) == 1
    assert "".join(m.text for m in sender.sent[1:]) == final.text
