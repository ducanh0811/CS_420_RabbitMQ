from fastapi import FastAPI
from fastapi.responses import JSONResponse


def create_app() -> FastAPI:
    app = FastAPI(title="AI Task Assistant", version="0.1.0")

    @app.get("/health/live")
    async def live() -> dict[str, str]:
        return {"status": "alive"}

    @app.get("/health/ready", response_class=JSONResponse)
    async def ready() -> JSONResponse:
        # Readiness must not claim that unimplemented durable workflows are available.
        return JSONResponse(status_code=503, content={"status": "foundation_only"})

    return app
