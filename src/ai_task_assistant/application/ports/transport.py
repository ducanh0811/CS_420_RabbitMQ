from typing import Protocol

from ai_task_assistant.contracts.messages import BrokerMessage


class MessagePublisher(Protocol):
    async def publish(self, message: BrokerMessage) -> None:
        """Return only after positive confirmation and no mandatory-routing return."""
        ...


class TelegramSender(Protocol):
    async def send_text(self, *, chat_id: int, text: str) -> int:
        """Send one plain-text chunk and return the Telegram message ID."""
        ...
