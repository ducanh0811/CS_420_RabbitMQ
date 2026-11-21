from datetime import UTC, datetime
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from ai_task_assistant.adapters.inbound.telegram.commands import parse_command
from ai_task_assistant.adapters.inbound.telegram.gateway import TelegramGateway
from ai_task_assistant.adapters.inbound.telegram.polling import TelegramPolling
from ai_task_assistant.application.tasks.submit import SubmitTask
from tests.fakes.storage import MemoryStore, MemoryUnitOfWork


def update(text="/help", *, update_id=1, user_id=12, chat_id=12, chat_type="private"):
    return {
        "update_id": update_id,
        "message": {
            "from": {"id": user_id},
            "chat": {"id": chat_id, "type": chat_type},
            "text": text,
        },
    }


@pytest.mark.parametrize("command", ["start", "help", "ask", "summarize", "status", "history"])
def test_parser_recognizes_commands_and_target_bot(command):
    parsed = parse_command(f" /{command}@MyBot  hello\r\nworld ", bot_username="mybot")
    assert parsed.name == command
    assert parsed.argument == "hello\nworld"
    assert parse_command(f"/{command}@OtherBot hello", bot_username="mybot") is None


@pytest.fixture
def setup_gateway():
    store = MemoryStore()

    def factory():
        return MemoryUnitOfWork(store)

    gateway = TelegramGateway(factory, bot_id=9, bot_username="mybot", submit=SubmitTask(factory))
    return store, gateway


async def test_task_admission_normalizes_input_and_deduplicates(setup_gateway):
    store, gateway = setup_gateway
    incoming = update("/ask@mybot  Why?\r\nMore ")
    await gateway.handle(incoming)
    await gateway.handle(incoming)
    assert len(store.tasks) == 1
    assert next(iter(store.tasks.values())).input_text == "Why?\nMore"
    assert len(store.notifications) == 1


@pytest.mark.parametrize(
    "text",
    [
        "/help",
        "/start",
        "/ask",
        "/summarize",
        "/status bad",
        "/history extra",
        "/unknown",
    ],
)
async def test_explanations_commit_one_no_task_intent(setup_gateway, text):
    store, gateway = setup_gateway
    await gateway.handle(update(text))
    await gateway.handle(update(text))
    assert store.updates == {(9, 1): None}
    assert not store.tasks
    assert len(store.notifications) == len(store.outbox) == 1
    notification = next(iter(store.notifications.values()))
    message, _ = next(iter(store.outbox.values()))
    assert notification.task_id is None and notification.ordinal == 0
    assert message.correlation_id == notification.id


async def test_plain_chat_admits_one_ask_without_slash(setup_gateway):
    store, gateway = setup_gateway
    incoming = update("  Xin chào\r\nTôi tên Linh  ")
    await gateway.handle(incoming)
    await gateway.handle(incoming)
    assert len(store.tasks) == 1
    task = next(iter(store.tasks.values()))
    assert task.kind.value == "ask" and task.input_text == "Xin chào\nTôi tên Linh"


@pytest.mark.parametrize("mode", ["caption", "reply", "bare"])
async def test_document_summary_admits_descriptor_not_network_work(setup_gateway, mode):
    from ai_task_assistant.application.ports.documents import DocumentRequest

    store, gateway = setup_gateway
    incoming = update("/summarize" if mode == "reply" else "")
    document = {"file_id": "telegram-file-id", "file_name": "notes.pdf", "file_size": 512}
    if mode == "reply":
        incoming["message"]["reply_to_message"] = {"document": document}
    else:
        incoming["message"].pop("text")
        incoming["message"]["document"] = document
        if mode == "caption":
            incoming["message"]["caption"] = "/summarize@mybot"
    await gateway.handle(incoming)
    await gateway.handle(incoming)
    assert len(store.tasks) == 1
    task = next(iter(store.tasks.values()))
    assert task.kind.value == "summarize" and task.prompt_version == "file-v1"
    assert DocumentRequest.decode(task.input_text).filename == "notes.pdf"


async def test_news_topic_admitted_and_oversized_file_is_explained(setup_gateway):
    store, gateway = setup_gateway
    await gateway.handle(update("/news trí tuệ nhân tạo"))
    task = next(iter(store.tasks.values()))
    assert task.kind.value == "news" and task.input_text == "trí tuệ nhân tạo"
    incoming = update("", update_id=2)
    incoming["message"]["document"] = {
        "file_id": "id",
        "file_name": "big.pdf",
        "file_size": 6 * 1024 * 1024,
    }
    await gateway.handle(incoming)
    assert len(store.tasks) == 1
    assert "5 MiB" in list(store.notifications.values())[-1].text


async def test_private_chat_and_other_bot_policy_durably_ignores(setup_gateway):
    store, gateway = setup_gateway
    await gateway.handle(update("/ask hi", chat_type="group"))
    await gateway.handle(update("/ask@other hi", update_id=2))
    await gateway.handle({"update_id": 3, "callback_query": {}})
    assert len(store.updates) == 3
    assert not store.notifications and not store.tasks


async def test_queries_are_scoped_and_show_independent_delivery(setup_gateway):
    store, gateway = setup_gateway
    await gateway.handle(update("/ask hi"))
    task_id = next(iter(store.tasks))
    await gateway.handle(update(f"/status {task_id}", update_id=2))
    assert "pending" in list(store.notifications.values())[-1].text
    await gateway.handle(update(f"/status {task_id}", update_id=3, user_id=99))
    assert "not found" in list(store.notifications.values())[-1].text.lower()
    await gateway.handle(update("/history", update_id=4))
    assert str(task_id) in list(store.notifications.values())[-1].text
    await gateway.handle(update(f"/status {uuid4()}", update_id=5))


async def test_failed_commit_rolls_back_and_propagates():
    store = MemoryStore()

    class FailingUow(MemoryUnitOfWork):
        async def commit(self):
            raise RuntimeError("database unavailable")

    def factory():
        return FailingUow(store)

    gateway = TelegramGateway(factory, bot_id=9, bot_username="bot", submit=SubmitTask(factory))
    with pytest.raises(RuntimeError):
        await gateway.handle(update())
    assert not store.updates and not store.notifications and not store.outbox


async def test_polling_offset_keeps_failed_update_pending():
    client = AsyncMock()
    client.get_updates.return_value = [update(update_id=5), update(update_id=6)]
    gateway = AsyncMock()
    gateway.handle.side_effect = [None, RuntimeError("commit failed")]
    polling = TelegramPolling(client, gateway)
    with pytest.raises(RuntimeError):
        await polling.poll_once()
    assert polling.offset == 6
    gateway.handle.side_effect = None
    client.get_updates.return_value = [update(update_id=6)]
    assert await polling.poll_once() == 7
    assert client.get_updates.call_args.kwargs["offset"] == 6


async def test_input_limit_is_explained_without_task():
    store = MemoryStore()

    def factory():
        return MemoryUnitOfWork(store)

    gateway = TelegramGateway(
        factory,
        bot_id=9,
        bot_username="bot",
        submit=SubmitTask(factory),
        max_input_chars=3,
        clock=lambda: datetime.now(UTC),
    )
    await gateway.handle(update("/ask long"))
    assert not store.tasks and len(store.notifications) == 1
