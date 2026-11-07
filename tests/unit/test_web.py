import httpx

from ai_task_assistant.entrypoints.web import create_app


async def test_health_distinguishes_liveness_from_unimplemented_readiness():
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=create_app()), base_url="http://test"
    ) as client:
        live = await client.get("/health/live")
        ready = await client.get("/health/ready")
    assert live.status_code == 200 and live.json() == {"status": "alive"}
    assert ready.status_code == 503 and ready.json() == {"status": "foundation_only"}
