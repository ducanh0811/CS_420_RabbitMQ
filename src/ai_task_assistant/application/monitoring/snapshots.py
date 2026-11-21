"""One bounded sampler shared by all SSE viewers; never consume broker work."""

import asyncio
import json
from collections.abc import AsyncIterator, Callable
from datetime import datetime

from ai_task_assistant.application.ports.monitoring import BrokerMetrics, DashboardReader
from ai_task_assistant.application.tasks.submit import utcnow


def json_value(value):
    if isinstance(value, datetime):
        return value.isoformat()
    raise TypeError("Unsupported monitoring value")


class SnapshotMonitor:
    def __init__(
        self,
        reader: DashboardReader,
        metrics: BrokerMetrics,
        *,
        clock: Callable[[], datetime] = utcnow,
        interval_seconds: float = 2,
        timeout_seconds: float = 5,
    ) -> None:
        if min(interval_seconds, timeout_seconds) <= 0:
            raise ValueError("Monitoring bounds must be positive")
        self.reader, self.metrics, self.clock = reader, metrics, clock
        self.interval, self.timeout = interval_seconds, timeout_seconds
        self.latest: dict | None = None
        self.sequence, self.subscribers = 0, 0
        self.condition = asyncio.Condition()
        self.sample_lock = asyncio.Lock()

    async def _source(self, reader, name: str) -> dict:
        try:
            async with asyncio.timeout(self.timeout):
                data = await reader.snapshot()
            return {**data, "available": True, "error": None}
        except Exception:
            return {"available": False, "error": f"{name}_unavailable"}

    async def sample(self) -> dict:
        async with self.sample_lock:
            database, rabbit = await asyncio.gather(
                self._source(self.reader, "database"),
                self._source(self.metrics, "rabbitmq"),
            )
            snapshot = {
                "observed_at": self.clock().isoformat(),
                "database": database,
                "rabbitmq": rabbit,
            }
            snapshot = json.loads(json.dumps(snapshot, default=json_value, allow_nan=False))
            async with self.condition:
                self.latest = snapshot
                self.sequence += 1
                self.condition.notify_all()
            return snapshot

    async def current(self) -> dict:
        return self.latest if self.latest is not None else await self.sample()

    async def run(self, stop: asyncio.Event) -> None:
        while not stop.is_set():
            await self.sample()
            try:
                await asyncio.wait_for(stop.wait(), timeout=self.interval)
            except TimeoutError:
                pass

    async def events(self) -> AsyncIterator[str]:
        if self.subscribers >= 32:
            yield 'event: unavailable\ndata: {"error":"viewer_limit"}\n\n'
            return
        self.subscribers += 1
        sequence = -1
        try:
            await self.current()
            while True:
                async with self.condition:
                    if sequence == self.sequence:
                        try:
                            await asyncio.wait_for(self.condition.wait(), timeout=15)
                        except TimeoutError:
                            pass
                    sequence, snapshot = self.sequence, self.latest
                yield (
                    f"id: {sequence}\nevent: snapshot\ndata: "
                    + json.dumps(snapshot, separators=(",", ":"), allow_nan=False)
                    + "\n\n"
                )
        finally:
            self.subscribers -= 1
