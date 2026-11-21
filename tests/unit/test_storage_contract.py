from dataclasses import replace
from datetime import timedelta
from uuid import uuid4

import pytest

from ai_task_assistant.application.ports.platform import DuplicateUpdate
from ai_task_assistant.contracts.messages import TaskMessage
from ai_task_assistant.domain.errors import StaleLease
from tests.fakes.storage import MemoryStore, MemoryUnitOfWork


@pytest.mark.parametrize("commit", [False, True])
async def test_task_update_and_outbox_commit_together(task, now, commit):
    store = MemoryStore()
    message = TaskMessage(
        message_id=uuid4(),
        correlation_id=task.id,
        created_at=now,
        task_id=task.id,
        task_kind=task.kind,
    )
    async with MemoryUnitOfWork(store) as uow:
        await uow.tasks.add(task)
        await uow.updates.add(bot_id=1, update_id=2, task_id=task.id)
        await uow.outbox.add(message, available_at=now)
        if commit:
            await uow.commit()
    assert bool(store.tasks) == bool(store.updates) == bool(store.outbox) == commit


async def test_exception_rolls_back_uncommitted_admission(task):
    store = MemoryStore()
    with pytest.raises(RuntimeError):
        async with MemoryUnitOfWork(store) as uow:
            await uow.tasks.add(task)
            await uow.updates.add(bot_id=1, update_id=2, task_id=task.id)
            raise RuntimeError("outbox write failed")
    assert not store.tasks and not store.updates and not store.outbox


async def test_explicit_rollback_rebinds_repositories(task):
    store = MemoryStore()
    async with MemoryUnitOfWork(store) as uow:
        await uow.tasks.add(task)
        await uow.rollback()
        assert await uow.tasks.get_owned(task.id, user_id=101, chat_id=202) is None
        await uow.commit()
    assert not store.tasks


async def test_update_deduplication_key_includes_bot(task):
    async with MemoryUnitOfWork(MemoryStore()) as uow:
        await uow.updates.add(bot_id=1, update_id=2, task_id=task.id)
        assert await uow.updates.find(bot_id=1, update_id=2) == task.id
        assert await uow.updates.find(bot_id=2, update_id=2) is None
        with pytest.raises(DuplicateUpdate) as duplicate:
            await uow.updates.add(bot_id=1, update_id=2, task_id=uuid4())
        assert duplicate.value.task_id == task.id


async def test_owned_lookup_and_history_filter_both_identifiers(task):
    store = MemoryStore()
    other_chat = replace(task, id=uuid4(), chat_id=999)
    other_user = replace(task, id=uuid4(), user_id=999)
    newer = replace(task, id=uuid4(), created_at=task.created_at + timedelta(seconds=1))
    async with MemoryUnitOfWork(store) as uow:
        for item in (task, other_chat, other_user, newer):
            await uow.tasks.add(item)
        assert await uow.tasks.get_owned(task.id, user_id=101, chat_id=999) is None
        assert await uow.tasks.get_owned(task.id, user_id=999, chat_id=202) is None
        assert await uow.tasks.get_owned(task.id, user_id=101, chat_id=202) == task
        assert await uow.tasks.history(user_id=101, chat_id=202, limit=1) == [newer]


async def test_active_claim_and_completed_redelivery_are_skipped(task, now):
    async with MemoryUnitOfWork(MemoryStore()) as uow:
        await uow.tasks.add(task)
        args = dict(generation=0, now=now, lease_seconds=90, max_attempts=3)
        claimed = await uow.tasks.claim(task.id, **args)
        assert claimed is not None
        assert await uow.tasks.claim(task.id, **args) is None
        done = claimed.complete(token=claimed.lease_token, result_text="Saved", now=now)
        await uow.tasks.save_claimed(done, token=claimed.lease_token, now=now)
        assert await uow.tasks.claim(task.id, **args) is None


async def test_stale_write_cannot_overwrite_current_snapshot(task, now):
    async with MemoryUnitOfWork(MemoryStore()) as uow:
        await uow.tasks.add(task)
        claimed = await uow.tasks.claim(
            task.id, generation=0, now=now, lease_seconds=90, max_attempts=3
        )
        done = claimed.complete(token=claimed.lease_token, result_text="Late", now=now)
        with pytest.raises(StaleLease):
            await uow.tasks.save_claimed(done, token=uuid4(), now=now)
        with pytest.raises(StaleLease):
            await uow.tasks.save_claimed(
                done, token=claimed.lease_token, now=now + timedelta(seconds=90)
            )
