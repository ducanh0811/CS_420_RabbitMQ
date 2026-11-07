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
