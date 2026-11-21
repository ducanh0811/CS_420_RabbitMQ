from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True, slots=True)
class NewsArticle:
    title: str
    url: str
    text: str


class NewsSource(Protocol):
    async def articles(self, topic: str, *, limit: int = 5) -> list[NewsArticle]: ...
