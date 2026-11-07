"""Async online migrations using the configured secret URL, never an embedded DSN."""

import asyncio

from alembic import context
from sqlalchemy.ext.asyncio import create_async_engine

from ai_task_assistant.adapters.outbound.postgres.models import Base
from ai_task_assistant.bootstrap.settings import PlatformSettings

config = context.config


def run_migrations(connection):
    context.configure(connection=connection, target_metadata=Base.metadata, compare_type=True)
    with context.begin_transaction():
        context.run_migrations()


async def online():
    engine = create_async_engine(
        PlatformSettings().database_url.get_secret_value(), hide_parameters=True
    )
    try:
        async with engine.connect() as connection:
            await connection.run_sync(run_migrations)
    finally:
        await engine.dispose()


if context.is_offline_mode():
    context.configure(url="postgresql://", target_metadata=Base.metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()
elif config.attributes.get("connection") is not None:
    run_migrations(config.attributes["connection"])
else:
    asyncio.run(online())
