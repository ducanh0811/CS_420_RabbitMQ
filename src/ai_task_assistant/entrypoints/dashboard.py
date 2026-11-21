"""Run the local read-only administrator console at http://127.0.0.1:8080."""

import argparse
import ipaddress
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import urlsplit
from uuid import UUID

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from ai_task_assistant.application.monitoring.snapshots import SnapshotMonitor

STATIC = Path(__file__).resolve().parents[1] / "adapters" / "inbound" / "dashboard" / "static"
Limit = Annotated[int, Query(ge=1, le=100)]
Offset = Annotated[int, Query(ge=0, le=1000000)]


class DashboardStaticFiles(StaticFiles):
    """Serve browser assets independently of host MIME/Windows registry settings."""

    async def get_response(self, path, scope):
        response = await super().get_response(path, scope)
        media_type = {
            ".js": "text/javascript",
            ".mjs": "text/javascript",
            ".css": "text/css",
        }.get(Path(path).suffix)
        if media_type and response.status_code in {200, 206, 304}:
            response.headers["Content-Type"] = media_type + "; charset=utf-8"
        return response


def create_app(*, reader=None, metrics=None, monitor=None, runtime=None) -> FastAPI:
    if reader is not None and metrics is not None and monitor is None:
        monitor = SnapshotMonitor(reader, metrics)

    @asynccontextmanager
    async def lifespan(app):
        if app.state.reader is not None:
            yield
            return
        from ai_task_assistant.bootstrap.dashboard import dashboard_runtime

        async with (runtime or dashboard_runtime)() as resources:
            app.state.reader, app.state.monitor = resources.reader, resources.monitor
            yield

    app = FastAPI(title="RabbitMQ Flow Console", lifespan=lifespan, docs_url=None, redoc_url=None)
    app.state.reader, app.state.monitor = reader, monitor

    @app.middleware("http")
    async def local_operator(request: Request, call_next):
        host = request.url.hostname
        if host not in {"localhost", "127.0.0.1", "::1", "[::1]"}:
            return JSONResponse(status_code=403, content={"error": "local_access_only"})
        if request.client is not None:
            try:
                local = ipaddress.ip_address(request.client.host).is_loopback
            except ValueError:
                local = False
            if not local:
                return JSONResponse(status_code=403, content={"error": "local_access_only"})
        origin = request.headers.get("origin")
        if origin and (
            urlsplit(origin).netloc != request.url.netloc
            or urlsplit(origin).scheme != request.url.scheme
        ):
            return JSONResponse(status_code=403, content={"error": "same_origin_only"})
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data:; connect-src 'self'; object-src 'none'; "
            "frame-ancestors 'none'; base-uri 'none'"
        )
        return response

    async def read(operation):
        try:
            return await operation
        except Exception:
            raise HTTPException(503, detail="database_unavailable") from None

    def resources():
        if app.state.reader is None or app.state.monitor is None:
            raise HTTPException(503, detail="dashboard_starting")
        return app.state.reader, app.state.monitor

    @app.get("/", include_in_schema=False)
    async def index():
        return FileResponse(STATIC / "index.html")

    @app.get("/health/live")
    async def live():
        return {"status": "alive"}

    @app.get("/health/ready")
    async def ready():
        _, monitor = resources()
        current = await monitor.current()
        healthy = current["database"]["available"] and current["rabbitmq"]["available"]
        return JSONResponse(
            status_code=200 if healthy else 503,
            content={"status": "ready" if healthy else "unavailable"},
        )

    @app.get("/api/dashboard/conversations")
    async def conversations(
        q: Annotated[str, Query(max_length=200)] = "",
        status: Literal["queued", "processing", "retry_scheduled", "completed", "failed"]
        | None = None,
        kind: Literal["ask", "summarize", "news"] | None = None,
        limit: Limit = 50,
        offset: Offset = 0,
    ):
        reader, _ = resources()
        return await read(
            reader.conversations(q=q, status=status, kind=kind, limit=limit, offset=offset)
        )

    @app.get("/api/dashboard/conversations/{user_id}/{chat_id}")
    async def conversation(user_id: int, chat_id: int, limit: Limit = 50, offset: Offset = 0):
        if not 1 <= user_id <= 2**63 - 1 or not -(2**63) <= chat_id <= 2**63 - 1:
            raise HTTPException(422, detail="identity_out_of_range")
        reader, _ = resources()
        return await read(reader.conversation(user_id, chat_id, limit=limit, offset=offset))

    @app.get("/api/dashboard/tasks/{task_id}")
    async def task(task_id: UUID):
        reader, _ = resources()
        result = await read(reader.task(task_id))
        if result is None:
            raise HTTPException(404, detail="task_not_found")
        return result

    @app.get("/api/dashboard/snapshot")
    async def snapshot():
        _, monitor = resources()
        return await monitor.current()

    @app.get("/api/dashboard/events")
    async def events():
        _, monitor = resources()
        return StreamingResponse(
            monitor.events(),
            media_type="text/event-stream",
            headers={"X-Accel-Buffering": "no", "Connection": "keep-alive"},
        )

    app.mount("/static", DashboardStaticFiles(directory=STATIC, check_dir=False), name="static")
    return app


def main():
    import uvicorn

    from ai_task_assistant.bootstrap.logging import configure_logging

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8080)
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("Port must be between 1 and 65535")
    configure_logging()
    uvicorn.run(
        "ai_task_assistant.entrypoints.dashboard:create_app",
        factory=True,
        host="127.0.0.1",
        port=args.port,
        access_log=False,
    )


if __name__ == "__main__":
    main()
