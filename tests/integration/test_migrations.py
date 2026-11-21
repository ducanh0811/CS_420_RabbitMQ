"""Migration replay is restricted to the fixture's isolated schema."""

from dataclasses import replace

import pytest
from alembic import command
from alembic.config import Config

from ai_task_assistant.adapters.outbound.postgres.unit_of_work import PostgresUnitOfWork
from ai_task_assistant.domain.tasks import TaskKind
from tests.integration.platform_fixtures import ROOT, database

pytestmark = pytest.mark.integration


async def test_news_kind_is_admitted_by_current_schema(task):
    news = replace(task, kind=TaskKind.NEWS)
    async with database() as sessions:
        async with PostgresUnitOfWork(sessions) as uow:
            await uow.tasks.add(news)
            await uow.commit()
        async with PostgresUnitOfWork(sessions) as uow:
            saved = await uow.tasks.get_owned(news.id, user_id=101, chat_id=202)
            assert saved.kind == TaskKind.NEWS


async def test_initial_migration_round_trip_leaves_a_usable_schema(task):
    async with database() as sessions:
        engine = sessions.kw["bind"]
        async with engine.begin() as connection:

            def round_trip(sync):
                cfg = Config(str(ROOT / "alembic.ini"))
                cfg.attributes["connection"] = sync
                command.downgrade(cfg, "base")
                command.upgrade(cfg, "head")
                command.check(cfg)

            await connection.run_sync(round_trip)
        async with PostgresUnitOfWork(sessions) as uow:
            await uow.tasks.add(task)
            await uow.commit()
        async with PostgresUnitOfWork(sessions) as uow:
            assert await uow.tasks.get_owned(task.id, user_id=101, chat_id=202) == task
