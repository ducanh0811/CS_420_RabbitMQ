"""Long polling advances acknowledgement only after durable gateway handling."""

import asyncio


class TelegramPolling:
    def __init__(self, client, gateway) -> None:
        self.client = client
        self.gateway = gateway
        self.offset: int | None = None

    async def poll_once(self, offset: int | None = None) -> int | None:
        if offset is not None:
            self.offset = offset
        updates = await self.client.get_updates(offset=self.offset, timeout=30)
        for update in updates:
            await self.gateway.handle(update)
            callback = update.get("callback_query")
            if isinstance(callback, dict) and isinstance(callback.get("id"), str):
                answer = getattr(self.client, "answer_callback_query", None)
                if answer is not None:
                    try:
                        await answer(callback["id"])
                    except Exception:
                        pass
            self.offset = update["update_id"] + 1
        return self.offset

    async def run(self, stop: asyncio.Event, *, heartbeat=None) -> None:
        while not stop.is_set():
            try:
                if heartbeat is not None:
                    await heartbeat()
                await self.poll_once()
            except asyncio.CancelledError:
                raise
            except Exception:
                # Keep the last committed offset; the next request retries the failed update.
                try:
                    await asyncio.wait_for(stop.wait(), timeout=1)
                except TimeoutError:
                    pass
