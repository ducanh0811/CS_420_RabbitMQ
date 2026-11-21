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
