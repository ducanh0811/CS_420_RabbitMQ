from dataclasses import replace
from datetime import timedelta
from uuid import uuid4

from ai_task_assistant.adapters.outbound.llm.fake import FakeLanguageModel
from ai_task_assistant.application.ports.delivery import DeliveryDecision
from ai_task_assistant.application.tasks.conversation import conversation_prompt
from ai_task_assistant.application.tasks.execute import ExecuteTask
from ai_task_assistant.domain.tasks import TaskKind, TaskStatus
from ai_task_assistant.features.ask.handler import AskHandler
from tests.fakes.storage import MemoryStore, MemoryUnitOfWork
from tests.unit.test_execution import envelope


def completed(task, *, seconds=-1, **changes):
    return replace(
        task,
        id=uuid4(),
        created_at=task.created_at + timedelta(seconds=seconds),
        status=TaskStatus.COMPLETED,
        input_text="My name is Linh",
        result_text="Hello Linh",
        **changes,
    )


def test_memory_excludes_foreign_future_nonchat_and_unfinished_turns(task):
    valid = completed(task)
    excluded = [
        completed(task, user_id=999),
        completed(task, chat_id=999),
        completed(task, seconds=1),
        completed(task, kind=TaskKind.SUMMARIZE),
        replace(task, id=uuid4(), input_text="queued-secret"),
    ]
    text = conversation_prompt(task, [valid])
    assert "Linh" in text and task.input_text in text
    assert conversation_prompt(task, excluded) == task.input_text


def test_memory_budget_and_turn_limit_keep_complete_recent_turns(task):
    rows = [replace(completed(task, seconds=-i), input_text=f"turn-{i}") for i in range(1, 9)]
    text = conversation_prompt(task, rows, max_chars=1000, max_turns=2)
    assert "turn-1" in text and "turn-2" in text and "turn-3" not in text
    huge = replace(rows[0], result_text="x" * 5000)
    assert conversation_prompt(task, [huge], max_chars=100) == task.input_text


async def test_worker_reconstruction_uses_saved_memory_without_modifying_raw_input(task):
    previous = completed(task)
    store = MemoryStore(tasks={previous.id: previous, task.id: task})
    model = FakeLanguageModel("Your name is Linh")
    now = task.created_at + timedelta(seconds=2)
    worker = ExecuteTask(
        lambda: MemoryUnitOfWork(store),
        lambda _: AskHandler(model),
        clock=lambda: now,
    )
    assert await worker(envelope(task)) == DeliveryDecision.COMMITTED
    assert "My name is Linh" in model.calls[0].prompt
    assert store.tasks[task.id].input_text == task.input_text
    # A fresh worker uses persisted task results, not process-local memory.
    followup = replace(task, id=uuid4(), created_at=now, input_text="What is my name?")
    store.tasks[followup.id] = followup
    fresh = ExecuteTask(
        lambda: MemoryUnitOfWork(store),
        lambda _: AskHandler(model),
        clock=lambda: now + timedelta(seconds=1),
    )
    assert await fresh(envelope(followup)) == DeliveryDecision.COMMITTED
    assert "Your name is Linh" in model.calls[-1].prompt
