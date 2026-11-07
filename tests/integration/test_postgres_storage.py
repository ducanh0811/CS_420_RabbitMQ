"""Exercise durable behavior through the shared storage interface on real PostgreSQL."""

from datetime import UTC, datetime
from uuid import uuid4

import pytest

from ai_task_assistant.adapters.outbound.postgres.unit_of_work import PostgresUnitOfWork
from ai_task_assistant.contracts.messages import TaskMessage

pytestmark = pytest.mark.integration


async def test_task_update_and_outbox_rollback_together(task):
    # The fixture will run the real Alembic migration in a unique test schema.
    from tests.integration.platform_fixtures import database

    async with database() as sessions:
        async with PostgresUnitOfWork(sessions) as uow:
            await uow.tasks.add(task)
            await uow.updates.add(bot_id=1, update_id=2, task_id=task.id)
            await uow.outbox.add(
                TaskMessage(
                    message_id=uuid4(),
                    correlation_id=task.id,
                    created_at=datetime.now(UTC),
                    task_id=task.id,
                    task_kind=task.kind,
                ),
                available_at=datetime.now(UTC),
            )
        async with PostgresUnitOfWork(sessions) as uow:
            assert await uow.tasks.get_owned(task.id, user_id=101, chat_id=202) is None
            assert await uow.updates.find(bot_id=1, update_id=2) is None
            assert await uow.outbox.claim_due(now=datetime.now(UTC), lease_seconds=30) == []


async def test_two_workers_cannot_claim_the_same_task(task):
    import asyncio

    from tests.integration.platform_fixtures import database

    async with database() as sessions:
        async with PostgresUnitOfWork(sessions) as uow:
            await uow.tasks.add(task)
            await uow.commit()

        async def claim():
            async with PostgresUnitOfWork(sessions) as uow:
                claimed = await uow.tasks.claim(
                    task.id, generation=0, now=task.created_at, lease_seconds=90, max_attempts=3
                )
                await uow.commit()
                return claimed

        results = await asyncio.gather(claim(), claim())
        assert sum(item is not None for item in results) == 1
        async with PostgresUnitOfWork(sessions) as uow:
            assert len(await uow.tasks.attempts(task.id)) == 1


async def test_final_reply_waits_for_accepted_and_keeps_saved_chunks(task):
    from datetime import timedelta

    from ai_task_assistant.domain.notifications import Notification
    from tests.integration.platform_fixtures import database

    accepted = Notification(uuid4(), task.id, task.chat_id, "Accepted", 0)
    final = Notification(uuid4(), task.id, task.chat_id, "Result", 1)
    current = datetime.now(UTC) + timedelta(seconds=1)
    async with database() as sessions:
        async with PostgresUnitOfWork(sessions) as uow:
            await uow.tasks.add(task)
            await uow.notifications.add(accepted)
            await uow.notifications.add(final)
            await uow.commit()
        current = datetime.now(UTC) + timedelta(seconds=1)
        async with PostgresUnitOfWork(sessions) as uow:
            assert (
                await uow.notifications.claim(
                    final.id, generation=0, now=current, lease_seconds=30, max_attempts=3
                )
                is None
            )
            sending = await uow.notifications.claim(
                accepted.id, generation=0, now=current, lease_seconds=30, max_attempts=3
            )
            await uow.notifications.prepare_chunks(
                accepted.id, ["Accepted"], token=sending.lease_token, now=current
            )
            await uow.notifications.record_chunk(
                accepted.id, 0, telegram_message_id=42, token=sending.lease_token, now=current
            )
            delivered = sending.deliver(token=sending.lease_token, now=current)
            await uow.notifications.save_claimed(delivered, token=sending.lease_token, now=current)
            await uow.commit()
        async with PostgresUnitOfWork(sessions) as uow:
            assert (await uow.notifications.chunks(accepted.id))[0].telegram_message_id == 42
            assert (
                await uow.notifications.claim(
                    final.id, generation=0, now=current, lease_seconds=30, max_attempts=3
                )
                is not None
            )


async def test_rate_gate_reservations_are_shared_between_transactions():
    from datetime import timedelta

    from tests.integration.platform_fixtures import database

    async with database() as sessions:
        current = datetime.now(UTC)
        async with PostgresUnitOfWork(sessions) as uow:
            assert (
                await uow.controls.acquire_rate(
                    {"telegram.global": 1, "telegram.chat.202": 2}, now=current
                )
                == current
            )
            await uow.commit()
        async with PostgresUnitOfWork(sessions) as uow:
            assert await uow.controls.acquire_rate(
                {"telegram.global": 1, "telegram.chat.202": 2}, now=current
            ) == current + timedelta(seconds=2)


async def test_concurrent_update_reservations_create_one_original_task(task):
    import asyncio
    from dataclasses import replace

    from tests.integration.platform_fixtures import database

    async with database() as sessions:

        async def admit():
            candidate = replace(task, id=uuid4())
            async with PostgresUnitOfWork(sessions) as uow:
                if await uow.updates.reserve(bot_id=7, update_id=8, task_id=candidate.id):
                    await uow.tasks.add(candidate)
                    task_id = candidate.id
                else:
                    task_id = await uow.updates.find(bot_id=7, update_id=8)
                await uow.commit()
                return task_id

        original, duplicate = await asyncio.gather(admit(), admit())
        assert original == duplicate
        async with PostgresUnitOfWork(sessions) as uow:
            assert len(await uow.tasks.history(user_id=101, chat_id=202)) == 1
            assert await uow.tasks.get_owned(original, user_id=101, chat_id=999) is None
            assert await uow.updates.reserve(bot_id=7, update_id=9)
            await uow.commit()
        async with PostgresUnitOfWork(sessions) as uow:
            assert await uow.updates.contains(bot_id=7, update_id=9)
            assert await uow.updates.find(bot_id=7, update_id=9) is None


async def test_task_completion_and_reply_intents_commit_together(task):
    from ai_task_assistant.contracts.messages import NotificationMessage
    from ai_task_assistant.domain.notifications import Notification
    from tests.integration.platform_fixtures import database

    async with database() as sessions:
        async with PostgresUnitOfWork(sessions) as uow:
            await uow.tasks.add(task)
            await uow.commit()
        async with PostgresUnitOfWork(sessions) as uow:
            claimed = await uow.tasks.claim(
                task.id, generation=0, now=task.created_at, lease_seconds=90, max_attempts=3
            )
            await uow.commit()
        async with PostgresUnitOfWork(sessions) as uow:
            done = claimed.complete(
                token=claimed.lease_token, result_text="saved", now=task.created_at
            )
            await uow.tasks.save_claimed(done, token=claimed.lease_token, now=task.created_at)
            notification = Notification(uuid4(), task.id, task.chat_id, "saved", 0)
            await uow.notifications.add(notification)
            await uow.outbox.add(
                NotificationMessage(
                    message_id=uuid4(),
                    correlation_id=task.id,
                    created_at=task.created_at,
                    notification_id=notification.id,
                ),
                available_at=task.created_at,
            )
            # No commit: a worker crash must not save only the completed task.
        async with PostgresUnitOfWork(sessions) as uow:
            assert (await uow.tasks.get(task.id)).status.value == "processing"
            assert await uow.notifications.for_task(task.id) == []
            assert await uow.outbox.pending_count() == 0


async def test_outbox_due_time_and_replaced_claim_are_enforced(task):
    from datetime import timedelta

    from ai_task_assistant.domain.errors import StaleLease
    from tests.integration.platform_fixtures import database

    async with database() as sessions:
        current = datetime.now(UTC)
        message = TaskMessage(
            message_id=uuid4(),
            correlation_id=task.id,
            created_at=current,
            task_id=task.id,
            task_kind=task.kind,
        )
        async with PostgresUnitOfWork(sessions) as uow:
            await uow.tasks.add(task)
            await uow.outbox.add(message, available_at=current + timedelta(seconds=10))
            await uow.commit()
        async with PostgresUnitOfWork(sessions) as uow:
            assert await uow.outbox.claim_due(now=current, lease_seconds=1) == []
            first = (
                await uow.outbox.claim_due(now=current + timedelta(seconds=10), lease_seconds=1)
            )[0]
            await uow.commit()
        async with PostgresUnitOfWork(sessions) as uow:
            assert (
                await uow.outbox.claim_due(now=current + timedelta(seconds=10), lease_seconds=1)
                == []
            )
            replacement = (
                await uow.outbox.claim_due(now=current + timedelta(seconds=11), lease_seconds=1)
            )[0]
            assert replacement.message.message_id == first.message.message_id
            await uow.commit()
        async with PostgresUnitOfWork(sessions) as uow:
            with pytest.raises(StaleLease):
                await uow.outbox.mark_published(
                    message.message_id, token=first.token, now=current + timedelta(seconds=11)
                )


async def test_notification_retry_keeps_chunks_and_fences_old_sender(task):
    from datetime import timedelta

    from ai_task_assistant.domain.errors import StaleLease
    from ai_task_assistant.domain.notifications import Notification
    from tests.integration.platform_fixtures import database

    async with database() as sessions:
        notification = Notification(uuid4(), None, 202, "onetwo", 0)
        async with PostgresUnitOfWork(sessions) as uow:
            await uow.notifications.add(notification)
            await uow.commit()
        current = datetime.now(UTC)
        async with PostgresUnitOfWork(sessions) as uow:
            first = await uow.notifications.claim(
                notification.id, generation=0, now=current, lease_seconds=30, max_attempts=3
            )
            await uow.notifications.prepare_chunks(
                notification.id, ["one", "two"], token=first.lease_token, now=current
            )
            await uow.notifications.record_chunk(
                notification.id, 0, telegram_message_id=42, token=first.lease_token, now=current
            )
            retry = first.schedule_retry(token=first.lease_token, now=current, max_attempts=3)
            await uow.notifications.save_claimed(
                retry,
                token=first.lease_token,
                now=current,
                available_at=current + timedelta(seconds=5),
            )
            await uow.commit()
        async with PostgresUnitOfWork(sessions) as uow:
            assert (
                await uow.notifications.claim(
                    notification.id, generation=1, now=current, lease_seconds=30, max_attempts=3
                )
                is None
            )
            assert (await uow.notifications.chunks(notification.id))[0].telegram_message_id == 42
            second = await uow.notifications.claim(
                notification.id,
                generation=1,
                now=current + timedelta(seconds=5),
                lease_seconds=30,
                max_attempts=3,
            )
            await uow.commit()
        async with PostgresUnitOfWork(sessions) as uow:
            with pytest.raises(StaleLease):
                await uow.notifications.record_chunk(
                    notification.id,
                    1,
                    telegram_message_id=43,
                    token=first.lease_token,
                    now=current + timedelta(seconds=5),
                )
            await uow.notifications.record_chunk(
                notification.id,
                1,
                telegram_message_id=43,
                token=second.lease_token,
                now=current + timedelta(seconds=5),
            )
            await uow.notifications.save_claimed(
                second.deliver(token=second.lease_token, now=current + timedelta(seconds=5)),
                token=second.lease_token,
                now=current + timedelta(seconds=5),
            )
            await uow.commit()
