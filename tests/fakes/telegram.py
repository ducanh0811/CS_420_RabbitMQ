from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class SentMessage:
    chat_id: int
    text: str
    message_id: int


class FakeTelegramSender:
    def __init__(self) -> None:
        self.sent: list[SentMessage] = []

    async def send_text(self, *, chat_id: int, text: str) -> int:
        message_id = len(self.sent) + 1
        self.sent.append(SentMessage(chat_id, text, message_id))
        return message_id
