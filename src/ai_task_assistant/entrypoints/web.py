from contextlib import asynccontextmanager
from hmac import compare_digest

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from ai_task_assistant.adapters.inbound.telegram.gateway import valid_update


def create_app(*, gateway=None, settings=None, readiness=None, runtime=None) -> FastAPI:
    """Inject offline dependencies, or a context-manager factory owning live resources.

    A runtime yields an object with gateway, settings and async readiness attributes.
    The default has no external configuration reads or active intake.
    """

    @asynccontextmanager
    async def lifespan(app):
        if runtime is None:
            yield
        else:
            async with runtime() as resources:
                app.state.gateway = resources.gateway
                app.state.settings = resources.settings
                app.state.readiness = resources.readiness
                yield

    app = FastAPI(title="AI Task Assistant", version="0.1.0", lifespan=lifespan)
    app.state.gateway = gateway
    app.state.settings = settings
    app.state.readiness = readiness

    @app.get("/health/live")
    async def live() -> dict[str, str]:
        return {"status": "alive"}

    @app.get("/health/ready", response_class=JSONResponse)
    async def ready() -> JSONResponse:
        if app.state.gateway is None or app.state.readiness is None:
            return JSONResponse(status_code=503, content={"status": "foundation_only"})
        try:
            available = await app.state.readiness()
        except Exception:
            available = False
        return JSONResponse(
            status_code=200 if available else 503,
            content={"status": "ready" if available else "unavailable"},
        )

    @app.post("/telegram/webhook", response_class=JSONResponse)
    async def webhook(request: Request) -> JSONResponse:
        config = app.state.settings
        if app.state.gateway is None or config is None or config.telegram_mode != "webhook":
            return JSONResponse(status_code=503, content={"status": "unavailable"})
        configured = config.telegram_webhook_secret
        secret = (
            configured.get_secret_value() if hasattr(configured, "get_secret_value") else configured
        )
        supplied = request.headers.get("X-Telegram-Bot-Api-Secret-Token", "")
        if not secret or not compare_digest(supplied.encode(), secret.encode()):
            return JSONResponse(status_code=403, content={"status": "forbidden"})
        try:
            update = await request.json()
        except (ValueError, UnicodeDecodeError):
            return JSONResponse(status_code=400, content={"status": "invalid_update"})
        if not valid_update(update):
            return JSONResponse(status_code=400, content={"status": "invalid_update"})
        try:
            await app.state.gateway.handle(update)
        except Exception:
            return JSONResponse(status_code=503, content={"status": "unavailable"})
        return JSONResponse(status_code=200, content={"status": "accepted"})

    return app


def create_live_app() -> FastAPI:
    from ai_task_assistant.bootstrap.bot import gateway_runtime
    from ai_task_assistant.bootstrap.settings import Settings

    settings = Settings()
    if settings.telegram_mode != "webhook":
        raise ValueError("Webhook gateway requires ASSISTANT_TELEGRAM_MODE=webhook")
    return create_app(runtime=lambda: gateway_runtime(settings))
