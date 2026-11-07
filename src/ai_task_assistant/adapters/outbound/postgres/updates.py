"""A compound unique key serializes concurrent admission for each Telegram update."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from ai_task_assistant.adapters.outbound.postgres.models import UpdateRow
from ai_task_assistant.application.ports.platform import DuplicateUpdate


class PostgresUpdates:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def find(self, *, bot_id: int, update_id: int) -> UUID | None:
        return await self.session.scalar(
            select(UpdateRow.task_id).where(
                UpdateRow.bot_id == bot_id, UpdateRow.update_id == update_id
            )
        )

    async def contains(self, *, bot_id: int, update_id: int) -> bool:
        return await self.session.get(UpdateRow, (bot_id, update_id)) is not None

    async def reserve(self, *, bot_id: int, update_id: int, task_id: UUID | None = None) -> bool:
        """Reserve before writes; False means return original admission, not a new task.

        The task foreign key is deferred until commit so reservation can come first.
        A duplicate without a task (help/invalid input) is distinguishable by contains.
        """
        statement = (
            insert(UpdateRow)
            .values(bot_id=bot_id, update_id=update_id, task_id=task_id)
            .on_conflict_do_nothing(index_elements=[UpdateRow.bot_id, UpdateRow.update_id])
            .returning(UpdateRow.bot_id)
        )
        return (await self.session.execute(statement)).scalar_one_or_none() is not None

    async def add(self, *, bot_id: int, update_id: int, task_id: UUID | None) -> None:
        if not await self.reserve(bot_id=bot_id, update_id=update_id, task_id=task_id):
            raise DuplicateUpdate(await self.find(bot_id=bot_id, update_id=update_id))
