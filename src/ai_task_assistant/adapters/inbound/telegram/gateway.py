"""Telegram intake: return only after a durable admission decision."""

from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from uuid import UUID, uuid4

from ai_task_assistant.adapters.inbound.telegram.commands import parse_command
from ai_task_assistant.application.ports.documents import DocumentRejected, DocumentRequest
from ai_task_assistant.application.ports.platform import UnitOfWorkFactory
from ai_task_assistant.application.tasks.queries import GetTaskStatus, ListTaskHistory
from ai_task_assistant.application.tasks.submit import AdmissionLimited, SubmitTask, utcnow
from ai_task_assistant.contracts.messages import NotificationMessage
from ai_task_assistant.domain.notifications import Notification
from ai_task_assistant.domain.tasks import TaskKind

HELP = (
    "Nhắn trực tiếp để trò chuyện; bot nhớ các lượt gần đây trong cùng hội thoại. "
    "Gửi TXT/MD/PDF kèm caption /summarize hoặc reply /summarize vào file. "
    "Dùng /news <chủ đề> để tóm tắt 5 bài BBC News có nguồn. "
    "/ask <question> và /summarize <text> vẫn dùng được. "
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
                text = message.get("text", message.get("caption", ""))
                if isinstance(text, str):
                    command = parse_command(text, bot_username=self.bot_username)
                    if command is not None:
                        document = message.get("document")
                        replied = message.get("reply_to_message")
                        if command.name == "summarize" and isinstance(replied, dict):
                            document = document or replied.get("document")
                        file_version = None
                        argument = command.argument
                        name = command.name
                        if document is not None and (name == "summarize" or not text.strip()):
                            try:
                                argument = self._document(document).encode()
                            except DocumentRejected as error:
                                await self._reserve_reply(
                                    update_id, chat_id=chat_id, text=str(error)
                                )
                                return
                            name, file_version = "summarize", "file-v1"
                        if name in ("ask", "summarize", "news"):
                            if not argument:
                                reply = (
                                    "Attach TXT/MD/PDF with /summarize in the caption, "
                                    "or reply /summarize to a file."
                                    if name == "summarize"
                                    else f"Usage: /{name} <text>."
                                )
                            elif len(argument) > self.max_input_chars:
                                reply = f"Input must be at most {self.max_input_chars} characters."
                            else:
                                try:
                                    await self.submit.execute(
                                        bot_id=self.bot_id,
                                        update_id=update_id,
                                        user_id=user_id,
                                        chat_id=chat_id,
                                        kind=TaskKind(name),
                                        input_text=argument,
                                        prompt_version=file_version,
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

    @staticmethod
    def _document(document: object) -> DocumentRequest:
        if not isinstance(document, dict):
            raise DocumentRejected("Please attach a TXT, MD or PDF file.")
        filename = document.get("file_name")
        if not isinstance(filename, str) or Path(filename).suffix.lower() not in {
            ".txt",
            ".md",
            ".markdown",
            ".pdf",
        }:
            raise DocumentRejected("Supported files: TXT, Markdown and textual PDF.")
        size = document.get("file_size")
        if size is not None and (type(size) is not int or not 0 < size <= 5 * 1024 * 1024):
            raise DocumentRejected("Document must be nonempty and at most 5 MiB.")
        return DocumentRequest(file_id=document.get("file_id"), filename=filename)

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
