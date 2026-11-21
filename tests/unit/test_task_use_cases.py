from copy import deepcopy
from dataclasses import replace
from datetime import timedelta
from uuid import uuid4

import pytest

from ai_task_assistant.application.tasks.queries import GetTaskStatus, ListTaskHistory
from ai_task_assistant.application.tasks.submit import AdmissionLimited, SubmitTask
from ai_task_assistant.contracts.messages import NotificationMessage, TaskMessage
from ai_task_assistant.domain.notifications import Notification, NotificationStatus
from ai_task_assistant.domain.tasks import TaskKind, TaskStatus
from tests.fakes.storage import MemoryOutbox, MemoryStore, MemoryTasks, MemoryUnitOfWork


def request(**overrides):
    return (
        dict(
            bot_id=1,
            update_id=20,
            user_id=101,
            chat_id=202,
            kind=TaskKind.ASK,
            input_text="What is RabbitMQ?",
        )
        | overrides
    )


@pytest.mark.parametrize("kind", list(TaskKind))
async def test_submit_commits_task_reservation_reply_and_both_intents(now, kind):
    store = MemoryStore()
    submit = SubmitTask(
        lambda: MemoryUnitOfWork(store),
        clock=lambda: now,
        model_id="selected-model",
        prompt_version="v2",
    )
    result = await submit.execute(**request(kind=kind))
    assert not result.duplicate
    assert len(store.tasks) == len(store.updates) == len(store.notifications) == 1
    task = store.tasks[result.task_id]
    assert (task.kind, task.status, task.user_id, task.chat_id) == (
        kind,
        TaskStatus.QUEUED,
        101,
        202,
    )
    assert task.input_text == "What is RabbitMQ?"
    assert (task.created_at, task.model_id, task.prompt_version) == (now, "selected-model", "v2")
    assert store.updates[(1, 20)] == task.id
    (reply,) = store.notifications.values()
    assert (reply.task_id, reply.chat_id, reply.ordinal) == (task.id, 202, 0)
    assert str(task.id) in reply.text
    assert reply.status == NotificationStatus.PENDING
    assert len(store.outbox) == 2
    (job,) = [m for m, _ in store.outbox.values() if isinstance(m, TaskMessage)]
    (send,) = [m for m, _ in store.outbox.values() if isinstance(m, NotificationMessage)]
    assert (job.task_id, job.task_kind, job.dispatch_generation) == (task.id, kind, 0)
    assert (send.notification_id, send.dispatch_generation) == (reply.id, 0)
    assert job.correlation_id == send.correlation_id == task.id
    assert all(m.created_at == due == now for m, due in store.outbox.values())
    assert all("What is RabbitMQ?" not in m.model_dump_json() for m, _ in store.outbox.values())


async def test_reservation_precedes_candidate_writes(now, monkeypatch):
    original_add = MemoryTasks.add

    async def require_reserved(self, task):
        assert self.store.updates[(1, 20)] == task.id
        await original_add(self, task)

    monkeypatch.setattr(MemoryTasks, "add", require_reserved)
    store = MemoryStore()
    result = await SubmitTask(lambda: MemoryUnitOfWork(store), clock=lambda: now).execute(
        **request()
    )
    assert result.task_id in store.tasks


async def test_duplicate_preserves_original_admission(now):
    store = MemoryStore()
    submit = SubmitTask(lambda: MemoryUnitOfWork(store), clock=lambda: now)
    first = await submit.execute(**request())
    original = deepcopy(store)
    again = await submit.execute(**request())
    assert again.duplicate and again.task_id == first.task_id
    assert store == original


async def test_same_update_id_from_another_bot_is_a_new_admission(now):
    store = MemoryStore()
    submit = SubmitTask(lambda: MemoryUnitOfWork(store), clock=lambda: now)
    first = await submit.execute(**request())
    second = await submit.execute(**request(bot_id=2))
    assert not second.duplicate and second.task_id != first.task_id
    assert len(store.tasks) == len(store.updates) == 2
    assert len(store.notifications) == 2 and len(store.outbox) == 4


async def test_no_task_duplicate_cannot_be_converted_to_ai_task(now):
    store = MemoryStore()
    async with MemoryUnitOfWork(store) as uow:
        await uow.updates.reserve(bot_id=1, update_id=20)
        await uow.commit()
    result = await SubmitTask(lambda: MemoryUnitOfWork(store), clock=lambda: now).execute(
        **request()
    )
    assert result.duplicate and result.task_id is None
    assert store.updates == {(1, 20): None}
    assert not store.tasks and not store.notifications and not store.outbox


@pytest.mark.parametrize("failure", ["first_intent", "second_intent", "commit"])
async def test_failed_admission_leaves_update_replayable(now, monkeypatch, failure):
    store = MemoryStore()
    calls = 0
    original_add = MemoryOutbox.add

    async def broken_add(self, message, *, available_at):
        nonlocal calls
        calls += 1
        await original_add(self, message, available_at=available_at)
        if calls == (1 if failure == "first_intent" else 2):
            raise RuntimeError("injected write failure")

    async def broken_commit(self):
        raise RuntimeError("injected commit failure")

    with monkeypatch.context() as patch:
        if failure == "commit":
            patch.setattr(MemoryUnitOfWork, "commit", broken_commit)
        else:
            patch.setattr(MemoryOutbox, "add", broken_add)
        with pytest.raises(RuntimeError, match="injected"):
            await SubmitTask(lambda: MemoryUnitOfWork(store), clock=lambda: now).execute(
                **request()
            )
    assert not store.tasks and not store.updates and not store.notifications and not store.outbox
    result = await SubmitTask(lambda: MemoryUnitOfWork(store), clock=lambda: now).execute(
        **request()
    )
    assert not result.duplicate and result.task_id in store.tasks


@pytest.mark.parametrize("text", ["", " \n\t", "x" * 13])
async def test_invalid_input_never_opens_transaction(text):
    def forbidden_uow():
        pytest.fail("Invalid input must be rejected before database writes")

    with pytest.raises(ValueError):
        await SubmitTask(forbidden_uow, max_input_chars=12).execute(**request(input_text=text))


async def test_input_at_limit_is_accepted(now):
    store = MemoryStore()
    result = await SubmitTask(
        lambda: MemoryUnitOfWork(store),
        clock=lambda: now,
        max_input_chars=12,
    ).execute(**request(input_text="x" * 12))
    assert store.tasks[result.task_id].input_text == "x" * 12


@pytest.mark.parametrize(
    "options",
    [
        {"max_input_chars": 0},
        {"model_id": " "},
        {"prompt_version": ""},
    ],
)
def test_invalid_submit_configuration(options):
    with pytest.raises(ValueError):
        SubmitTask(lambda: MemoryUnitOfWork(MemoryStore()), **options)


@pytest.mark.parametrize("delivery", [NotificationStatus.PENDING, NotificationStatus.FAILED])
async def test_status_keeps_completed_computation_separate_from_delivery(task, delivery):
    completed = replace(task, status=TaskStatus.COMPLETED, result_text="Saved answer")
    accepted = Notification(
        id=uuid4(),
        task_id=task.id,
        chat_id=202,
        text="Accepted",
        ordinal=0,
        status=NotificationStatus.DELIVERED,
    )
    final = Notification(
        id=uuid4(),
        task_id=task.id,
        chat_id=202,
        text="Saved answer",
        ordinal=1,
        status=delivery,
    )
    store = MemoryStore(
        tasks={task.id: completed},
        notifications={final.id: final, accepted.id: accepted},
    )
    result = await GetTaskStatus(lambda: MemoryUnitOfWork(store)).execute(
        task.id,
        user_id=101,
        chat_id=202,
    )
    assert result.task.status == TaskStatus.COMPLETED
    assert result.task.result_text == "Saved answer"
    assert tuple(n.status for n in result.notifications) == (NotificationStatus.DELIVERED, delivery)


@pytest.mark.parametrize("user_id,chat_id", [(999, 202), (101, 999)])
async def test_status_denies_other_user_or_chat(task, user_id, chat_id):
    store = MemoryStore(tasks={task.id: task})
    status = GetTaskStatus(lambda: MemoryUnitOfWork(store))
    assert await status.execute(task.id, user_id=user_id, chat_id=chat_id) is None
    assert await status.execute(uuid4(), user_id=101, chat_id=202) is None


async def test_history_returns_latest_ten_owned_tasks(task):
    owned = [
        replace(task, id=uuid4(), created_at=task.created_at + timedelta(seconds=i))
        for i in range(12)
    ]
    excluded = [
        replace(owned[-1], id=uuid4(), user_id=999),
        replace(owned[-1], id=uuid4(), chat_id=999),
    ]
    store = MemoryStore(tasks={t.id: t for t in owned + excluded})
    history = ListTaskHistory(lambda: MemoryUnitOfWork(store))
    result = await history.execute(user_id=101, chat_id=202)
    assert [t.id for t in result] == [t.id for t in reversed(owned[2:])]
    assert await history.execute(user_id=888, chat_id=202) == []


async def test_admission_rate_limit_is_atomic_and_duplicate_does_not_use_budget(now):
    store = MemoryStore()
    clock = [now]
    submit = SubmitTask(
        lambda: MemoryUnitOfWork(store), clock=lambda: clock[0], admission_interval_seconds=2
    )
    await submit.execute(**request())
    assert (await submit.execute(**request())).duplicate
    with pytest.raises(AdmissionLimited):
        await submit.execute(**request(update_id=21))
    assert len(store.tasks) == len(store.updates) == 1
    clock[0] += timedelta(seconds=2)
    assert not (await submit.execute(**request(update_id=21))).duplicate
