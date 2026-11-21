"""Synthetic offline sources for the explicitly fake demo; never live discovery."""

from ai_task_assistant.application.ports.news import NewsArticle


class FakeNewsSource:
    async def articles(self, topic: str, *, limit: int = 5) -> list[NewsArticle]:
        return [
            NewsArticle(
                title=f"Synthetic demo article {i}",
                url=f"https://example.invalid/bbc-demo/{i}",
                text=f"Offline fictional source about {topic}, number {i}.",
            )
            for i in range(1, limit + 1)
        ]
