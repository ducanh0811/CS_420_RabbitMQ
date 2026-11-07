"""Isolated live PostgreSQL schemas; never drop or clear application tables."""

from contextlib import asynccontextmanager
from pathlib import Path
from uuid import uuid4

from alembic import command
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from ai_task_assistant.bootstrap.settings import PlatformSettings

ROOT = Path(__file__).resolve().parents[2]


@asynccontextmanager
async def database():
    url = PlatformSettings().database_url.get_secret_value()
    schema = "test_platform_" + uuid4().hex
    admin = create_async_engine(url, hide_parameters=True, pool_pre_ping=True)
    engine = create_async_engine(
        url, hide_parameters=True, connect_args={"server_settings": {"search_path": schema}}
    )
    try:
        async with admin.begin() as connection:
            await connection.execute(text(f'CREATE SCHEMA "{schema}"'))
        async with engine.begin() as connection:

            def migrate(sync_connection):
                cfg = Config(str(ROOT / "alembic.ini"))
                cfg.attributes["connection"] = sync_connection
                command.upgrade(cfg, "head")

            await connection.run_sync(migrate)
        yield async_sessionmaker(engine, expire_on_commit=False)
    finally:
        await engine.dispose()
        async with admin.begin() as connection:
            await connection.execute(text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
        await admin.dispose()


@asynccontextmanager
async def broker():
    from ai_task_assistant.adapters.outbound.rabbitmq.connection import RabbitBroker
    from ai_task_assistant.adapters.outbound.rabbitmq.topology import Topology

    topology = Topology(prefix="test_" + uuid4().hex + ".")
    async with RabbitBroker(
        PlatformSettings().rabbitmq_url.get_secret_value(), topology=topology
    ) as rabbit:
        try:
            yield rabbit
        finally:
            channel = await rabbit.connection.channel()
            for name in topology.queues:
                await channel.queue_delete(name)
            for name in topology.exchanges:
                await channel.exchange_delete(name)
            await channel.close()
