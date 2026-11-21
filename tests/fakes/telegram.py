from collections import deque
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class SentMessage:
    chat_id: int
    text: str
    message_id: int


class FakeTelegramSender:
    def __init__(self, *, outcomes: list[Exception | None] | None = None) -> None:
        self.sent: list[SentMessage] = []
        self.calls: list[tuple[int, str]] = []
        self.outcomes = deque(outcomes or [])

    async def send_text(self, *, chat_id: int, text: str) -> int:
        self.calls.append((chat_id, text))
        if self.outcomes:
            outcome = self.outcomes.popleft()
            if outcome is not None:
                raise outcome
        message_id = len(self.sent) + 1
        self.sent.append(SentMessage(chat_id, text, message_id))
        return message_id
