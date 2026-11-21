from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
from pydantic import SecretStr

from ai_task_assistant.entrypoints.web import create_app


async def test_health_distinguishes_liveness_from_unimplemented_readiness():
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=create_app()), base_url="http://test"
    ) as client:
        live = await client.get("/health/live")
        ready = await client.get("/health/ready")
    assert live.status_code == 200 and live.json() == {"status": "alive"}
    assert ready.status_code == 503 and ready.json() == {"status": "foundation_only"}


@pytest.mark.parametrize(
    "payload",
    [{}, {"update_id": True}, {"update_id": -1}, [], {"update_id": 1, "message": "bad"}],
)
async def test_webhook_rejects_malformed_update(payload):
    gateway = AsyncMock()
    app = create_app(
        gateway=gateway,
        settings=SimpleNamespace(
            telegram_mode="webhook", telegram_webhook_secret=SecretStr("test-secret")
        ),
        readiness=AsyncMock(return_value=True),
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.post(
            "/telegram/webhook",
            json=payload,
            headers={"X-Telegram-Bot-Api-Secret-Token": "test-secret"},
        )
    assert response.status_code == 400
    gateway.handle.assert_not_awaited()


async def test_webhook_authenticates_and_waits_for_gateway_commit():
    gateway = AsyncMock()
    app = create_app(
        gateway=gateway,
        settings=SimpleNamespace(
            telegram_mode="webhook", telegram_webhook_secret=SecretStr("test-secret")
        ),
        readiness=AsyncMock(return_value=True),
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        assert (await client.get("/health/ready")).status_code == 200
        assert (await client.post("/telegram/webhook", json={"update_id": 1})).status_code == 403
        response = await client.post(
            "/telegram/webhook",
            json={"update_id": 1},
            headers={"X-Telegram-Bot-Api-Secret-Token": "test-secret"},
        )
        assert response.status_code == 200
        gateway.handle.assert_awaited_once_with({"update_id": 1})
        gateway.handle.side_effect = RuntimeError("database unavailable")
        response = await client.post(
            "/telegram/webhook",
            json={"update_id": 2},
            headers={"X-Telegram-Bot-Api-Secret-Token": "test-secret"},
        )
        assert response.status_code == 503


async def test_polling_mode_disables_webhook_and_readiness_errors_are_unavailable():
    app = create_app(
        gateway=AsyncMock(),
        settings=SimpleNamespace(telegram_mode="polling"),
        readiness=AsyncMock(side_effect=RuntimeError("offline")),
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        assert (await client.get("/health/ready")).status_code == 503
        assert (await client.post("/telegram/webhook", json={"update_id": 1})).status_code == 503
