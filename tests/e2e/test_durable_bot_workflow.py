"""Actual gateway/workflows over isolated PostgreSQL and RabbitMQ, fake providers."""

from dataclasses import replace
from datetime import timedelta
from uuid import uuid4

import pytest
from sqlalchemy import func, select

from ai_task_assistant.adapters.outbound.llm.fake import FakeLanguageModel
from ai_task_assistant.adapters.outbound.news.fake import FakeNewsSource
from ai_task_assistant.adapters.outbound.postgres.models import (
    ChunkRow,
    NotificationRow,
    OutboxRow,
    TaskRow,
    UpdateRow,
)
from ai_task_assistant.adapters.outbound.postgres.unit_of_work import PostgresUnitOfWork
from ai_task_assistant.adapters.outbound.rabbitmq.consumer import RabbitConsumer
from ai_task_assistant.application.outbox.dispatcher import Dispatcher
from ai_task_assistant.application.ports.delivery import DeliveryDecision
from ai_task_assistant.bootstrap import bot
from ai_task_assistant.bootstrap.settings import Settings
from ai_task_assistant.contracts.messages import NotificationMessage, TaskMessage, parse_message
from ai_task_assistant.domain.notifications import NotificationStatus
from ai_task_assistant.domain.tasks import TaskStatus
from tests.fakes.telegram import FakeTelegramSender
from tests.integration.platform_fixtures import broker, database

pytestmark = [pytest.mark.integration, pytest.mark.e2e]


@pytest.mark.parametrize("command", ["ask", "chat", "summarize", "file", "news"])
async def test_real_bot_workflows_commit_results_and_chunks_before_ack(command, monkeypatch, task):
    model = FakeLanguageModel(
        "Persisted deterministic answer. " * (80 if command == "news" else 260)
    )
    monkeypatch.setattr(bot, "FakeLanguageModel", lambda: model)
    monkeypatch.setattr(bot, "BbcNewsSource", lambda _: FakeNewsSource())

    class Documents:
        async def read(self, *, file_id, filename):
            assert file_id == "file-id" and filename == "notes.pdf"
            return "Persisted document source text."

    monkeypatch.setattr(bot, "TelegramDocumentSource", lambda _: Documents())
    settings = Settings(
        _env_file=None,
        ai_provider="fake",
        ai_model="fake-v1",
        telegram_bot_token="offline-test-token",
        telegram_global_interval_seconds=0.001,
        telegram_chat_interval_seconds=0.001,
    )
    sender = FakeTelegramSender()
    async with database() as sessions, broker() as rabbit:

        def factory():
            return PostgresUnitOfWork(sessions)

        gateway = bot.build_gateway(settings, factory, {"id": 91, "username": "workflowbot"})
        worker = bot.build_worker(settings, factory, http=None)
        notifier = bot.build_notifier(settings, factory, sender, bot_id=91)
        dispatcher = Dispatcher(factory, rabbit.publisher)
        if command == "chat":
            previous = replace(
                task,
                id=uuid4(),
                status=TaskStatus.COMPLETED,
                input_text="memory_name_Linh",
                result_text="Hello Linh",
            )
            foreign = replace(previous, id=uuid4(), user_id=999, input_text="foreign_secret")
            future = replace(
                previous,
                id=uuid4(),
                created_at=bot.utcnow() + timedelta(days=1),
                input_text="future_secret",
            )
            async with factory() as uow:
                for row in (previous, foreign, future):
                    await uow.tasks.add(row)
                await uow.commit()
        update = {
            "update_id": 51,
            "message": {
                "from": {"id": 101},
                "chat": {"id": 202, "type": "private"},
                "text": f"/{command}@workflowbot Explain durable queues.",
            },
        }
        if command == "chat":
            update["message"]["text"] = "Explain durable queues."
        elif command == "file":
            update["message"].pop("text")
            update["message"]["caption"] = "/summarize"
            update["message"]["document"] = {
                "file_id": "file-id",
                "file_name": "notes.pdf",
                "file_size": 100,
            }
        await gateway.handle(update)
        await gateway.handle(update)
        async with factory() as uow:
            tasks = await uow.tasks.history(user_id=101, chat_id=202)
            assert len(tasks) == (3 if command == "chat" else 1)
            task_id = await uow.updates.find(bot_id=91, update_id=51)
            assert len(await uow.notifications.for_task(task_id)) == 1
            assert await uow.outbox.pending_count() == 2
        assert (await dispatcher.dispatch_once()).published == 2
        channel = await rabbit.consumer_channel()
        task_queue = await channel.get_queue(rabbit.topology.task_queue)
        reply_queue = await channel.get_queue(rabbit.topology.notification_queue)
        task_consumer = RabbitConsumer(
            channel, queue_name=task_queue.name, message_type=TaskMessage
        )
        reply_consumer = RabbitConsumer(
            channel, queue_name=reply_queue.name, message_type=NotificationMessage
        )

        async def deliver_reply():
            delivery = await reply_queue.get(timeout=5)
            parsed = parse_message(delivery.body)

            async def check_commit_before_ack(message):
                decision = await notifier(message)
                assert decision is DeliveryDecision.COMMITTED
                assert not delivery.processed
                # A fresh SQL transaction sees delivery state and all successful IDs.
                async with factory() as uow:
                    saved = await uow.notifications.get(parsed.notification_id)
                    chunks = await uow.notifications.chunks(parsed.notification_id)
                    assert saved.status is NotificationStatus.DELIVERED
                    assert chunks and all(c.telegram_message_id for c in chunks)
                return decision

            await reply_consumer.handle(delivery, check_commit_before_ack)
            assert delivery.processed

        await deliver_reply()  # Accepted reply commits independently of computation.
        delivery = await task_queue.get(timeout=5)
        original_task_message = parse_message(delivery.body)
        saved_result = None

        async def check_result_before_ack(message):
            nonlocal saved_result
            decision = await worker(message)
            assert decision is DeliveryDecision.COMMITTED
            assert not delivery.processed
            async with factory() as uow:
                saved = await uow.tasks.get(task_id)
                assert saved.status is TaskStatus.COMPLETED
                assert model.response in saved.result_text
                if command == "news":
                    assert all(
                        f"https://example.invalid/bbc-demo/{i}" in saved.result_text
                        for i in range(1, 6)
                    )
                saved_result = saved.result_text
                replies = await uow.notifications.for_task(task_id)
                assert [n.status for n in replies] == [
                    NotificationStatus.DELIVERED,
                    NotificationStatus.PENDING,
                ]
                assert await uow.outbox.pending_count() == 1
            return decision

        await task_consumer.handle(delivery, check_result_before_ack)
        assert delivery.processed
        assert (await dispatcher.dispatch_once()).published == 1
        await deliver_reply()
        expected_calls = 5 if command == "news" else 1
        assert len(model.calls) == expected_calls
        if command == "chat":
            assert "memory_name_Linh" in model.calls[0].prompt
            assert "foreign_secret" not in model.calls[0].prompt
            assert "future_secret" not in model.calls[0].prompt
        assert "accepted" in sender.sent[0].text
        assert "".join(m.text for m in sender.sent[1:]) == f"Task {task_id}\n\n{saved_result}"

        # A duplicate broker delivery passes the production consumer and committed
        # terminal-state path without another provider call or final reply intent.
        await rabbit.publisher.publish(original_task_message)
        duplicate = await task_queue.get(timeout=5)
        await task_consumer.handle(duplicate, worker)
        assert duplicate.processed
        await gateway.handle(update)
        assert len(model.calls) == expected_calls
        async with factory() as uow:
            assert (await uow.tasks.get(task_id)).attempt_count == 1
            assert len(await uow.tasks.attempts(task_id)) == 1
            replies = await uow.notifications.for_task(task_id)
            assert len(replies) == 2
            assert all(n.status is NotificationStatus.DELIVERED for n in replies)
            assert await uow.outbox.pending_count() == 0
        async with sessions() as session:
            counts = [
                await session.scalar(select(func.count()).select_from(row))
                for row in (TaskRow, UpdateRow, NotificationRow, OutboxRow, ChunkRow)
            ]
            assert counts == [4 if command == "chat" else 1, 1, 2, 3, len(sender.sent)]
        assert await task_queue.get(fail=False) is None
        assert await reply_queue.get(fail=False) is None
        await channel.close()
