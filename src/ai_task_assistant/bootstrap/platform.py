"""Member A composition: no AI provider or Telegram network calls are wired here."""

import asyncio
import signal
from collections.abc import Callable
from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker, create_async_engine

from ai_task_assistant.adapters.outbound.postgres.unit_of_work import PostgresUnitOfWork
from ai_task_assistant.bootstrap.settings import PlatformSettings


@dataclass
class DatabaseRuntime:
    engine: AsyncEngine
    uow: Callable[[], PostgresUnitOfWork]

    async def close(self):
        await self.engine.dispose()


def build_database(settings: PlatformSettings) -> DatabaseRuntime:
    engine = create_async_engine(
        settings.database_url.get_secret_value(),
        pool_pre_ping=True,
        hide_parameters=True,
        connect_args={
            "timeout": 10,
            "command_timeout": 10,
            "server_settings": {"statement_timeout": "10000", "lock_timeout": "5000"},
        },
    )
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    return DatabaseRuntime(engine, lambda: PostgresUnitOfWork(sessions))


def shutdown_event() -> asyncio.Event:
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop.set)
        except NotImplementedError:
            signal.signal(sig, lambda *_: loop.call_soon_threadsafe(stop.set))
    return stop
