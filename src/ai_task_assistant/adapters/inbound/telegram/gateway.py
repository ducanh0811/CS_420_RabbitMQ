"""Telegram intake: return only after a durable admission decision."""

from collections.abc import Callable
from datetime import datetime
from uuid import UUID, uuid4

from ai_task_assistant.adapters.inbound.telegram.commands import parse_command
from ai_task_assistant.application.ports.platform import UnitOfWorkFactory
from ai_task_assistant.application.tasks.queries import GetTaskStatus, ListTaskHistory
from ai_task_assistant.application.tasks.submit import AdmissionLimited, SubmitTask, utcnow
from ai_task_assistant.contracts.messages import NotificationMessage
from ai_task_assistant.domain.notifications import Notification
from ai_task_assistant.domain.tasks import TaskKind

HELP = (
    "Send /ask <question> or /summarize <text>. "
    "Use /status <task UUID> to see computation and delivery status, "
    "/history for your latest ten tasks, and /help for these instructions. "
    "Commands are available in private chats."
)


def valid_update(update: object) -> bool:
    return (
        isinstance(update, dict)
        and type(update.get("update_id")) is int
        and update["update_id"] >= 0
        and ("message" not in update or isinstance(update["message"], dict))
    )


class TelegramGateway:
    def __init__(
        self,
        uow_factory: UnitOfWorkFactory,
        *,
        bot_id: int,
        bot_username: str,
        submit: SubmitTask,
        max_input_chars: int = 12000,
        admission_interval_seconds: float = 1,
        clock: Callable[[], datetime] = utcnow,
    ) -> None:
        if bot_id <= 0 or not bot_username or max_input_chars <= 0:
            raise ValueError("Bot identity and positive input limit are required")
        if admission_interval_seconds < 0:
            raise ValueError("Admission interval cannot be negative")
        self.uow_factory = uow_factory
        self.bot_id = bot_id
        self.bot_username = bot_username
        self.submit = submit
        self.max_input_chars = max_input_chars
        self.clock = clock

    async def handle(self, update: dict) -> None:
        if not valid_update(update):
            raise ValueError("Invalid Telegram update envelope")
        update_id = update["update_id"]
        # Avoid fresh queries for a durable duplicate, including no-task updates.
        async with self.uow_factory() as uow:
            if await uow.updates.contains(bot_id=self.bot_id, update_id=update_id):
                return
        message = update.get("message")
        chat_id = None
        reply = None
        if isinstance(message, dict):
            chat = message.get("chat")
            sender = message.get("from")
            if (
                isinstance(chat, dict)
                and chat.get("type") == "private"
                and type(chat.get("id")) is int
                and isinstance(sender, dict)
                and type(sender.get("id")) is int
                and not sender.get("is_bot", False)
            ):
                chat_id = chat["id"]
                user_id = sender["id"]
                text = message.get("text")
                if isinstance(text, str):
                    command = parse_command(text, bot_username=self.bot_username)
                    if command is not None:
                        if command.name in ("ask", "summarize"):
                            if not command.argument:
                                reply = f"Usage: /{command.name} <text>."
                            elif len(command.argument) > self.max_input_chars:
                                reply = f"Input must be at most {self.max_input_chars} characters."
                            else:
                                try:
                                    await self.submit.execute(
                                        bot_id=self.bot_id,
                                        update_id=update_id,
                                        user_id=user_id,
                                        chat_id=chat_id,
                                        kind=TaskKind(command.name),
                                        input_text=command.argument,
                                    )
                                except AdmissionLimited:
                                    reply = "Please wait before submitting another task."
                                else:
                                    return
                        else:
                            reply = await self._reply(
                                command.name, command.argument, user_id=user_id, chat_id=chat_id
                            )
                else:
                    reply = "Please send a text command. " + HELP
        await self._reserve_reply(update_id, chat_id=chat_id, text=reply)

    async def _reply(self, name: str, argument: str, *, user_id: int, chat_id: int) -> str:
        if name in ("help", "start") and not argument:
            return HELP
        if name == "history" and not argument:
            tasks = await ListTaskHistory(self.uow_factory).execute(
                user_id=user_id, chat_id=chat_id
            )
            return (
                "\n".join(f"{t.id} {t.kind.value}: {t.status.value}" for t in tasks)
                or "No tasks yet."
            )
        if name == "status":
            try:
                task_id = UUID(argument)
            except ValueError:
                return "Usage: /status <task UUID>."
            view = await GetTaskStatus(self.uow_factory).execute(
                task_id, user_id=user_id, chat_id=chat_id
            )
            if view is None:
                return "Task not found."
            delivery = ", ".join(f"{n.ordinal}: {n.status.value}" for n in view.notifications)
            return f"Task {view.task.id}: {view.task.status.value}. Delivery: {delivery or 'none'}."
        return "Unknown command or invalid arguments. " + HELP

    async def _reserve_reply(
        self, update_id: int, *, chat_id: int | None, text: str | None
    ) -> None:
        now = self.clock()
        async with self.uow_factory() as uow:
            if not await uow.updates.reserve(bot_id=self.bot_id, update_id=update_id):
                await uow.rollback()
                return
            if chat_id is not None and text is not None:
                notification = Notification(
                    id=uuid4(), task_id=None, chat_id=chat_id, text=text, ordinal=0
                )
                await uow.notifications.add(notification)
                await uow.outbox.add(
                    NotificationMessage(
                        message_id=uuid4(),
                        correlation_id=notification.id,
                        created_at=now,
                        notification_id=notification.id,
                    ),
                    available_at=now,
                )
            await uow.commit()
