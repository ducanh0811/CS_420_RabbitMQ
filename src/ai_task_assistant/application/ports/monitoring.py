"""Read-only admin projections, separate from operational task repositories."""

from typing import Protocol
from uuid import UUID


class DashboardReader(Protocol):
    async def conversations(
        self,
        *,
        q: str = "",
        status: str | None = None,
        kind: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict: ...

    async def conversation(
        self, user_id: int, chat_id: int, *, limit: int = 50, offset: int = 0
    ) -> dict: ...

    async def task(self, task_id: UUID) -> dict | None: ...

    async def snapshot(self) -> dict: ...


class BrokerMetrics(Protocol):
    async def snapshot(self) -> dict: ...
