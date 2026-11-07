"""Real durable platform checks; test callbacks stand in for Member B workflows."""

from datetime import UTC, datetime
from uuid import uuid4

import pytest

from ai_task_assistant.adapters.outbound.postgres.unit_of_work import PostgresUnitOfWork
from ai_task_assistant.application.outbox.dispatcher import Dispatcher
from ai_task_assistant.contracts.messages import TaskMessage, parse_message
from tests.integration.platform_fixtures import broker, database

pytestmark = pytest.mark.integration


async def test_committed_outbox_reaches_broker_and_is_marked_published(task):
    async with database() as sessions, broker() as rabbit:
        message = TaskMessage(
            message_id=uuid4(),
            correlation_id=task.id,
            created_at=datetime.now(UTC),
            task_id=task.id,
            task_kind=task.kind,
        )
        async with PostgresUnitOfWork(sessions) as uow:
            await uow.tasks.add(task)
            await uow.outbox.add(message, available_at=datetime.now(UTC))
            await uow.commit()
        dispatcher = Dispatcher(lambda: PostgresUnitOfWork(sessions), rabbit.publisher)
        report = await dispatcher.dispatch_once()
        assert report.published == 1
        async with PostgresUnitOfWork(sessions) as uow:
            assert await uow.outbox.pending_count() == 0
        queue = await rabbit.channel.get_queue(rabbit.topology.task_queue)
        delivery = await queue.get(timeout=5)
        assert parse_message(delivery.body) == message
        await delivery.ack()


async def test_expired_worker_is_retried_then_failed_with_a_fenced_old_token(task):
    from datetime import timedelta

    from ai_task_assistant.application.outbox.recovery import LeaseRecovery
    from ai_task_assistant.domain.errors import StaleLease
    from ai_task_assistant.domain.tasks import TaskStatus

    async with database() as sessions:

        def factory():
            return PostgresUnitOfWork(sessions)

        async with factory() as uow:
            await uow.tasks.add(task)
            first = await uow.tasks.claim(
                task.id, generation=0, now=task.created_at, lease_seconds=1, max_attempts=2
            )
            await uow.commit()
        now = task.created_at + timedelta(seconds=2)
        recovery = LeaseRecovery(factory, clock=lambda: now, retry_seconds=0)
        assert (await recovery.recover_once()).tasks_retried == 1
        async with factory() as uow:
            recovered = await uow.tasks.get(task.id)
            assert recovered.status == TaskStatus.RETRY_SCHEDULED
            assert recovered.dispatch_generation == 1
            old_result = first.complete(
                token=first.lease_token, result_text="stale", now=task.created_at
            )
            with pytest.raises(StaleLease):
                await uow.tasks.save_claimed(old_result, token=first.lease_token, now=now)
        async with factory() as uow:
            second = await uow.tasks.claim(
                task.id, generation=1, now=now, lease_seconds=1, max_attempts=99
            )
            assert second.attempt_count == 2
            await uow.commit()
        now += timedelta(seconds=2)
        assert (await recovery.recover_once()).tasks_failed == 1
        async with factory() as uow:
            failed = await uow.tasks.get(task.id)
            assert failed.status == TaskStatus.FAILED
            assert failed.error_code == "processing_lease_expired"
            assert (await uow.notifications.for_task(task.id))[0].text
            assert len(await uow.tasks.attempts(task.id)) == 2


async def test_uncertain_publication_reuses_the_original_message_id(task):
    from datetime import timedelta

    async with database() as sessions, broker() as rabbit:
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
            await uow.outbox.add(message, available_at=current)
            await uow.commit()

        class AcceptedThenDisconnected:
            async def publish(self, item):
                await rabbit.publisher.publish(item)
                raise ConnectionError("confirmation outcome was uncertain")

        def factory():
            return PostgresUnitOfWork(sessions)

        first = Dispatcher(factory, AcceptedThenDisconnected(), clock=lambda: current)
        assert (await first.dispatch_once()).failed == 1
        async with factory() as uow:
            assert await uow.outbox.pending_count() == 1
        current += timedelta(seconds=5)
        second = Dispatcher(factory, rabbit.publisher, clock=lambda: current)
        assert (await second.dispatch_once()).published == 1
        queue = await rabbit.channel.get_queue(rabbit.topology.task_queue)
        for _ in range(2):
            delivery = await queue.get(timeout=5)
            assert parse_message(delivery.body).message_id == message.message_id
            await delivery.ack()


async def test_notification_expiry_does_not_change_completed_task(task):
    from datetime import timedelta

    from ai_task_assistant.application.outbox.recovery import LeaseRecovery
    from ai_task_assistant.domain.notifications import Notification, NotificationStatus

    async with database() as sessions:

        def factory():
            return PostgresUnitOfWork(sessions)

        async with factory() as uow:
            await uow.tasks.add(task)
            claimed = await uow.tasks.claim(
                task.id, generation=0, now=task.created_at, lease_seconds=90, max_attempts=3
            )
            await uow.tasks.save_claimed(
                claimed.complete(
                    token=claimed.lease_token, result_text="persisted", now=task.created_at
                ),
                token=claimed.lease_token,
                now=task.created_at,
            )
            notification = Notification(uuid4(), task.id, task.chat_id, "persisted", 0)
            await uow.notifications.add(notification)
            await uow.commit()
        current = datetime.now(UTC)
        async with factory() as uow:
            sending = await uow.notifications.claim(
                notification.id, generation=0, now=current, lease_seconds=1, max_attempts=3
            )
            await uow.notifications.prepare_chunks(
                notification.id, ["persisted"], token=sending.lease_token, now=current
            )
            await uow.notifications.record_chunk(
                notification.id, 0, telegram_message_id=99, token=sending.lease_token, now=current
            )
            await uow.commit()
        current += timedelta(seconds=2)
        report = await LeaseRecovery(factory, clock=lambda: current).recover_once()
        assert report.notifications_delivered == 1
        async with factory() as uow:
            assert (await uow.tasks.get(task.id)).status.value == "completed"
            assert (
                await uow.notifications.get(notification.id)
            ).status == NotificationStatus.DELIVERED


async def test_real_commit_before_ack_skips_computation_on_redelivery(task):
    from ai_task_assistant.adapters.outbound.rabbitmq.consumer import RabbitConsumer
    from ai_task_assistant.application.ports.delivery import DeliveryDecision

    async with database() as sessions, broker() as rabbit:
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
            await uow.commit()
        attempts_started = []

        async def application_callback(item):
            # This fixture callback illustrates the required transaction convention;
            # it is not Member B's production worker implementation.
            async with PostgresUnitOfWork(sessions) as uow:
                claimed = await uow.tasks.claim(
                    item.task_id,
                    generation=item.dispatch_generation,
                    now=current,
                    lease_seconds=90,
                    max_attempts=3,
                )
                if claimed is not None:
                    attempts_started.append(claimed.attempt_count)
                    done = claimed.complete(
                        token=claimed.lease_token, result_text="Saved result", now=current
                    )
                    await uow.tasks.save_claimed(done, token=claimed.lease_token, now=current)
                await uow.commit()
            return DeliveryDecision.COMMITTED

        channel = await rabbit.consumer_channel()
        queue = await channel.get_queue(rabbit.topology.task_queue)
        consumer = RabbitConsumer(channel, queue_name=queue.name, message_type=TaskMessage)
        for _ in range(2):
            await rabbit.publisher.publish(message)
            await consumer.handle(await queue.get(timeout=5), application_callback)
        assert attempts_started == [1]
        async with PostgresUnitOfWork(sessions) as uow:
            assert (await uow.tasks.get(task.id)).result_text == "Saved result"
