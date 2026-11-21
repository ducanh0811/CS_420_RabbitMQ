import asyncio
from datetime import timedelta
from types import SimpleNamespace
from uuid import uuid4

import httpx

from ai_task_assistant.bootstrap.bot import build_gateway, build_notifier, build_worker
from ai_task_assistant.bootstrap.settings import Settings
from ai_task_assistant.domain.tasks import TaskStatus
from tests.fakes.storage import MemoryStore, MemoryUnitOfWork
from tests.fakes.telegram import FakeTelegramSender
from tests.unit.test_execution import envelope


async def test_bot_builders_connect_gateway_saved_task_worker_and_notifier(now):
    store = MemoryStore()

    def factory():
        return MemoryUnitOfWork(store)

    settings = Settings(_env_file=None)
    gateway = build_gateway(settings, factory, {"id": 1, "username": "mybot"})
    await gateway.handle(
        {
            "update_id": 1,
            "message": {
                "from": {"id": 101},
                "chat": {"id": 202, "type": "private"},
                "text": "/ask What is RabbitMQ?",
            },
        }
    )
    (task,) = store.tasks.values()
    async with httpx.AsyncClient() as http:
        worker = build_worker(settings, factory, http)
        await worker(envelope(task))
    assert store.tasks[task.id].status == TaskStatus.COMPLETED
    assert len(store.notifications) == 2
    sender = FakeTelegramSender()
    notifier = build_notifier(settings, factory, sender, bot_id=1)
    # The saved acceptance is sendable through the runtime's actual chunking registration.
    accepted = next(n for n in store.notifications.values() if n.ordinal == 0)
    from ai_task_assistant.application.tasks.submit import utcnow
    from tests.unit.test_notification_delivery import message

    await notifier(message(accepted, utcnow()))
    assert len(sender.sent) == 1 and str(task.id) in sender.sent[0].text


async def test_role_heartbeat_recovers_from_a_failed_transaction(monkeypatch):
    from ai_task_assistant.bootstrap.bot import heartbeat

    store = MemoryStore()
    stop = asyncio.Event()
    original_commit = MemoryUnitOfWork.commit
    attempts = 0

    async def fail_once(self):
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise RuntimeError("temporary database outage")
        await original_commit(self)
        stop.set()

    monkeypatch.setattr(MemoryUnitOfWork, "commit", fail_once)
    await asyncio.wait_for(
        heartbeat(lambda: MemoryUnitOfWork(store), "gateway", stop, retry_seconds=0.001), timeout=1
    )
    assert attempts == 2
    assert len(store.heartbeats) == 1


async def test_readiness_uses_configured_heartbeat_freshness(now, monkeypatch):
    from ai_task_assistant.bootstrap import bot

    store = MemoryStore(
        heartbeats={
            uuid4(): (role, now - timedelta(seconds=60))
            for role in ("worker", "notifier", "dispatcher")
        }
    )

    class Broker:
        def __init__(self, *args):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

    monkeypatch.setattr(bot, "utcnow", lambda: now)
    monkeypatch.setattr(bot, "RabbitBroker", Broker)
    resources = bot.GatewayRuntime(
        None,
        Settings(_env_file=None, heartbeat_stale_seconds=30),
        SimpleNamespace(uow=lambda: MemoryUnitOfWork(store)),
        None,
    )
    assert not await resources.readiness()


def test_cli_missing_token_reports_actionable_setting_without_secrets(monkeypatch, capsys):
    import pytest

    from ai_task_assistant.entrypoints import bot

    monkeypatch.setattr("sys.argv", ["assistant-bot"])
    monkeypatch.setattr(bot, "Settings", lambda: Settings(_env_file=None))
    with pytest.raises(SystemExit) as stopped:
        bot.main()
    assert stopped.value.code == 1
    assert "Telegram bot token" in capsys.readouterr().err
