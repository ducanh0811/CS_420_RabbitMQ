"""Serial workflow fake checks; these do not establish SQL concurrency guarantees."""

from dataclasses import replace
from datetime import timedelta
from uuid import uuid4

import pytest

from ai_task_assistant.contracts.messages import TaskMessage
from ai_task_assistant.domain.errors import InvalidTransition, StaleLease
from ai_task_assistant.domain.notifications import Notification, NotificationStatus
from ai_task_assistant.domain.tasks import TaskStatus
from tests.fakes.storage import MemoryStore, MemoryUnitOfWork


async def test_task_retry_due_time_attempts_and_frozen_budget(task, now):
    store = MemoryStore()
    async with MemoryUnitOfWork(store) as uow:
        await uow.tasks.add(replace(task, created_at=now))
        first = await uow.tasks.claim(
            task.id, generation=0, now=now, lease_seconds=30, max_attempts=2
        )
        retry = first.schedule_retry(token=first.lease_token, now=now, max_attempts=2)
        due = now + timedelta(seconds=5)
        await uow.tasks.save_claimed(retry, token=first.lease_token, now=now, available_at=due)
        await uow.commit()
    async with MemoryUnitOfWork(store) as uow:
        assert await uow.tasks.get(task.id) == retry
        assert (
            await uow.tasks.claim(task.id, generation=1, now=now, lease_seconds=30, max_attempts=99)
            is None
        )
        second = await uow.tasks.claim(
            task.id, generation=1, now=due, lease_seconds=30, max_attempts=99
        )
        with pytest.raises(InvalidTransition):
            second.schedule_retry(token=second.lease_token, now=due, max_attempts=99)
        forged_retry = replace(
            second,
            status=TaskStatus.RETRY_SCHEDULED,
            dispatch_generation=2,
            lease_token=None,
            lease_until=None,
        )
        with pytest.raises(InvalidTransition):
            await uow.tasks.save_claimed(forged_retry, token=second.lease_token, now=due)
        done = second.complete(token=second.lease_token, now=due, result_text="answer")
        with pytest.raises(InvalidTransition):
            await uow.tasks.save_claimed(
                replace(done, user_id=999), token=second.lease_token, now=due
            )
        await uow.tasks.save_claimed(done, token=second.lease_token, now=due)
        attempts = await uow.tasks.attempts(task.id)
        assert [a.outcome for a in attempts] == ["retry_scheduled", "completed"]
        assert attempts[0].finished_at == now
        assert attempts[1].attempt_number == 2


async def test_notification_order_chunks_and_retry_due_time(task, now):
    async with MemoryUnitOfWork(MemoryStore()) as uow:
        first = Notification(uuid4(), task.id, task.chat_id, "first reply", 0)
        second = Notification(uuid4(), task.id, task.chat_id, "second", 1)
        await uow.notifications.add(first)
        await uow.notifications.add(second)
        args = dict(generation=0, now=now, lease_seconds=30, max_attempts=3)
        assert await uow.notifications.claim(second.id, **args) is None
        claimed = await uow.notifications.claim(first.id, **args)
        await uow.notifications.prepare_chunks(
            first.id, ["first ", "reply"], token=claimed.lease_token, now=now
        )
        with pytest.raises(InvalidTransition):
            await uow.notifications.record_chunk(
                first.id, 1, telegram_message_id=2, token=claimed.lease_token, now=now
            )
        await uow.notifications.record_chunk(
            first.id, 0, telegram_message_id=1, token=claimed.lease_token, now=now
        )
        with pytest.raises(InvalidTransition):
            await uow.notifications.save_claimed(
                claimed.deliver(token=claimed.lease_token, now=now),
                token=claimed.lease_token,
                now=now,
            )
        retry = claimed.schedule_retry(token=claimed.lease_token, now=now, max_attempts=3)
        due = now + timedelta(seconds=5)
        await uow.notifications.save_claimed(
            retry, token=claimed.lease_token, now=now, available_at=due
        )
        assert await uow.notifications.get(first.id) == retry
        assert (
            await uow.notifications.claim(
                first.id, generation=1, now=now, lease_seconds=30, max_attempts=3
            )
            is None
        )
        claimed = await uow.notifications.claim(
            first.id, generation=1, now=due, lease_seconds=30, max_attempts=3
        )
        assert (await uow.notifications.chunks(first.id))[0].telegram_message_id == 1
        with pytest.raises(InvalidTransition):
            await uow.notifications.prepare_chunks(
                first.id, ["first reply"], token=claimed.lease_token, now=due
            )
        await uow.notifications.record_chunk(
            first.id, 1, telegram_message_id=2, token=claimed.lease_token, now=due
        )
        await uow.notifications.save_claimed(
            claimed.deliver(token=claimed.lease_token, now=due), token=claimed.lease_token, now=due
        )
        assert await uow.notifications.claim(second.id, **(args | {"now": due})) is not None


async def test_outbox_expiry_release_and_published_fencing(task, now):
    async with MemoryUnitOfWork(MemoryStore()) as uow:
        message = TaskMessage(
            message_id=uuid4(),
            correlation_id=task.id,
            created_at=now,
            task_id=task.id,
            task_kind=task.kind,
        )
        await uow.outbox.add(message, available_at=now)
        (first,) = await uow.outbox.claim_due(now=now, lease_seconds=5)
        assert await uow.outbox.claim_due(now=now, lease_seconds=5) == []
        later = now + timedelta(seconds=5)
        (second,) = await uow.outbox.claim_due(now=later, lease_seconds=5)
        assert second.message.message_id == message.message_id
        assert second.publication_attempts == 2
        with pytest.raises(StaleLease):
            await uow.outbox.mark_published(message.message_id, token=first.token, now=later)
        due = later + timedelta(seconds=2)
        await uow.outbox.release(
            message.message_id,
            token=second.token,
            now=later,
            available_at=due,
            error_code="publish_failed",
        )
        assert await uow.outbox.claim_due(now=later, lease_seconds=5) == []
        (third,) = await uow.outbox.claim_due(now=due, lease_seconds=5)
        await uow.outbox.mark_published(message.message_id, token=third.token, now=due)
        assert await uow.outbox.pending_count() == 0
        assert await uow.outbox.claim_due(now=due, lease_seconds=5) == []


async def test_rate_denial_reserves_nothing_and_controls_commit_roll_back(now):
    store = MemoryStore()
    async with MemoryUnitOfWork(store) as uow:
        assert await uow.controls.acquire_rate({"global": 2}, now=now) == now
        due = now + timedelta(seconds=2)
        assert await uow.controls.acquire_rate({"global": 2, "chat": 10}, now=now) == due
        assert await uow.controls.acquire_rate({"chat": 10}, now=now) == now
        instance = uuid4()
        await uow.controls.heartbeat(instance_id=instance, role="worker", now=now)
        await uow.commit()
    async with MemoryUnitOfWork(store) as uow:
        assert (await uow.controls.status(now=now))["active_roles"] == ["worker"]
        assert await uow.controls.acquire_rate({"global": 2}, now=now) == due
        await uow.controls.heartbeat(instance_id=uuid4(), role="notifier", now=now)
    async with MemoryUnitOfWork(store) as uow:
        assert (await uow.controls.status(now=now))["active_roles"] == ["worker"]


async def test_recovery_uses_saved_budget_and_known_sent_chunks(task, now):
    async with MemoryUnitOfWork(MemoryStore()) as uow:
        await uow.tasks.add(replace(task, created_at=now))
        await uow.tasks.claim(task.id, generation=0, now=now, lease_seconds=5, max_attempts=1)
        reply = Notification(uuid4(), task.id, task.chat_id, "reply", 0)
        await uow.notifications.add(reply)
        claimed = await uow.notifications.claim(
            reply.id, generation=0, now=now, lease_seconds=5, max_attempts=1
        )
        await uow.notifications.prepare_chunks(
            reply.id, ["reply"], token=claimed.lease_token, now=now
        )
        await uow.notifications.record_chunk(
            reply.id, 0, telegram_message_id=1, token=claimed.lease_token, now=now
        )
        due = now + timedelta(seconds=5)
        tasks = await uow.tasks.recover_expired(now=due, available_at=due, max_attempts=99)
        replies = await uow.notifications.recover_expired(
            now=due, available_at=due, max_attempts=99
        )
        assert tasks[0].status == TaskStatus.FAILED
        assert replies[0].status == NotificationStatus.DELIVERED
        assert (await uow.tasks.attempts(task.id))[0].outcome == "lease_expired"


async def test_telegram_scripted_failures_keep_known_successes():
    from ai_task_assistant.domain.errors import TransientProviderError
    from tests.fakes.telegram import FakeTelegramSender

    sender = FakeTelegramSender(outcomes=[None, TransientProviderError("retry"), None])
    assert await sender.send_text(chat_id=1, text="first") == 1
    with pytest.raises(TransientProviderError):
        await sender.send_text(chat_id=1, text="second")
    assert await sender.send_text(chat_id=1, text="second") == 2
    assert [message.text for message in sender.sent] == ["first", "second"]
    assert len(sender.calls) == 3


async def test_task_cannot_claim_before_initial_due(task, now):
    async with MemoryUnitOfWork(MemoryStore()) as uow:
        await uow.tasks.add(replace(task, created_at=now + timedelta(seconds=1)))
        assert (
            await uow.tasks.claim(task.id, generation=0, now=now, lease_seconds=5, max_attempts=1)
            is None
        )


async def test_notification_forged_outcome_and_replaced_chunk_are_rejected(task, now):
    async with MemoryUnitOfWork(MemoryStore()) as uow:
        reply = Notification(uuid4(), task.id, task.chat_id, "reply", 0)
        await uow.notifications.add(reply)
        claimed = await uow.notifications.claim(
            reply.id, generation=0, now=now, lease_seconds=5, max_attempts=1
        )
        await uow.notifications.prepare_chunks(
            reply.id, ["reply"], token=claimed.lease_token, now=now
        )
        await uow.notifications.record_chunk(
            reply.id, 0, telegram_message_id=1, token=claimed.lease_token, now=now
        )
        with pytest.raises(InvalidTransition):
            await uow.notifications.record_chunk(
                reply.id, 0, telegram_message_id=2, token=claimed.lease_token, now=now
            )
        done = claimed.deliver(token=claimed.lease_token, now=now)
        with pytest.raises(InvalidTransition):
            await uow.notifications.save_claimed(
                replace(done, chat_id=999), token=claimed.lease_token, now=now
            )
        with pytest.raises(StaleLease):
            await uow.notifications.record_chunk(
                reply.id,
                0,
                telegram_message_id=1,
                token=claimed.lease_token,
                now=now + timedelta(seconds=5),
            )


async def test_uncommitted_claim_metadata_rolls_back(task, now):
    store = MemoryStore()
    saved_task = replace(task, created_at=now)
    reply = Notification(uuid4(), task.id, task.chat_id, "reply", 0)
    message = TaskMessage(
        message_id=uuid4(),
        correlation_id=task.id,
        created_at=now,
        task_id=task.id,
        task_kind=task.kind,
    )
    async with MemoryUnitOfWork(store) as uow:
        await uow.tasks.add(saved_task)
        await uow.notifications.add(reply)
        await uow.outbox.add(message, available_at=now)
        await uow.commit()
    async with MemoryUnitOfWork(store) as uow:
        await uow.tasks.claim(task.id, generation=0, now=now, lease_seconds=5, max_attempts=1)
        claimed = await uow.notifications.claim(
            reply.id, generation=0, now=now, lease_seconds=5, max_attempts=1
        )
        await uow.notifications.prepare_chunks(
            reply.id, ["reply"], token=claimed.lease_token, now=now
        )
        await uow.outbox.claim_due(now=now, lease_seconds=5)
    assert store.tasks[task.id] == saved_task
    assert store.notifications[reply.id] == reply
    assert not store.task_attempts
    assert not store.task_limits
    assert not store.notification_limits
    assert not store.notification_chunks
    assert not store.outbox_leases
    assert not store.publication_attempts


async def test_notification_saved_budget_prevents_retry_after_last_attempt(task, now):
    async with MemoryUnitOfWork(MemoryStore()) as uow:
        reply = Notification(uuid4(), task.id, task.chat_id, "reply", 0)
        await uow.notifications.add(reply)
        claimed = await uow.notifications.claim(
            reply.id, generation=0, now=now, lease_seconds=5, max_attempts=1
        )
        with pytest.raises(InvalidTransition):
            claimed.schedule_retry(token=claimed.lease_token, now=now, max_attempts=99)
        forged_retry = replace(
            claimed,
            status=NotificationStatus.RETRY_SCHEDULED,
            dispatch_generation=1,
            lease_token=None,
            lease_until=None,
        )
        with pytest.raises(InvalidTransition):
            await uow.notifications.save_claimed(forged_retry, token=claimed.lease_token, now=now)
        due = now + timedelta(seconds=5)
        recovered = await uow.notifications.recover_expired(
            now=due, available_at=due, max_attempts=99
        )
        assert recovered[0].status == NotificationStatus.FAILED
