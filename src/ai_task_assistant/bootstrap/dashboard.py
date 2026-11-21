"""Lifecycle for local dashboard database reads and HTTP queue statistics."""

import asyncio
from contextlib import asynccontextmanager
from types import SimpleNamespace

import httpx
from sqlalchemy.ext.asyncio import async_sessionmaker

from ai_task_assistant.adapters.outbound.postgres.dashboard import PostgresDashboardReader
from ai_task_assistant.adapters.outbound.rabbitmq.management import RabbitManagementReader
from ai_task_assistant.application.monitoring.snapshots import SnapshotMonitor
from ai_task_assistant.bootstrap.platform import build_database
from ai_task_assistant.bootstrap.settings import PlatformSettings


@asynccontextmanager
async def dashboard_runtime():
    settings = PlatformSettings()
    database = build_database(settings)
    stop = asyncio.Event()
    sampler = None
    try:
        async with httpx.AsyncClient(timeout=4, follow_redirects=False) as http:
            reader = PostgresDashboardReader(
                async_sessionmaker(database.engine, expire_on_commit=False),
                stale_seconds=settings.heartbeat_stale_seconds,
            )
            metrics = RabbitManagementReader(
                http,
                settings.rabbitmq_management_url.get_secret_value(),
                settings.rabbitmq_url.get_secret_value(),
            )
            monitor = SnapshotMonitor(reader, metrics)
            await monitor.sample()
            sampler = asyncio.create_task(monitor.run(stop))
            yield SimpleNamespace(reader=reader, metrics=metrics, monitor=monitor)
    finally:
        stop.set()
        if sampler is not None:
            sampler.cancel()
            await asyncio.gather(sampler, return_exceptions=True)
        await database.close()
