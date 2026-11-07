"""Short, explicit transactions. Never share an instance across asyncio tasks."""

from types import TracebackType

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from ai_task_assistant.adapters.outbound.postgres.controls import PostgresControls
from ai_task_assistant.adapters.outbound.postgres.notifications import PostgresNotifications
from ai_task_assistant.adapters.outbound.postgres.outbox import PostgresOutbox
from ai_task_assistant.adapters.outbound.postgres.tasks import PostgresTasks
from ai_task_assistant.adapters.outbound.postgres.updates import PostgresUpdates


class PostgresUnitOfWork:
    def __init__(self, sessions: async_sessionmaker[AsyncSession]):
        self.sessions = sessions
        self.session: AsyncSession | None = None

    async def __aenter__(self):
        if self.session is not None:
            raise RuntimeError("Use a new unit of work for each transaction")
        self.session = self.sessions()
        self.tasks = PostgresTasks(self.session)
        self.updates = PostgresUpdates(self.session)
        self.outbox = PostgresOutbox(self.session)
        self.notifications = PostgresNotifications(self.session)
        self.controls = PostgresControls(self.session)
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ):
        assert self.session is not None
        try:
            await self.session.rollback()
        finally:
            await self.session.close()

    async def commit(self) -> None:
        assert self.session is not None
        await self.session.commit()

    async def rollback(self) -> None:
        assert self.session is not None
        await self.session.rollback()
