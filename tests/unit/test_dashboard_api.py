import httpx
import pytest
import starlette.responses

from ai_task_assistant.entrypoints.dashboard import create_app


class Reader:
    async def conversations(self, **filters):
        return {
            "items": [{"user_id": "9007199254740993", "chat_id": "202"}],
            "total": 1,
            "filters": filters,
        }

    async def conversation(self, user_id, chat_id, **options):
        return {"items": [], "total": 0}

    async def task(self, task_id):
        return None

    async def snapshot(self):
        return {"tasks": {"completed": 3}, "events": []}


class Metrics:
    async def snapshot(self):
        return {"queues": []}


@pytest.mark.parametrize(
    ("asset", "expected"),
    [("app.js", "text/javascript"), ("history.mjs", "text/javascript"), ("app.css", "text/css")],
)
async def test_static_asset_mime_types_ignore_host_registry(monkeypatch, asset, expected):
    # Windows can register .js as text/plain; browsers reject that for modules.
    monkeypatch.setattr(
        starlette.responses, "guess_type", lambda *args, **kwargs: ("text/plain", None)
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=create_app(reader=Reader(), metrics=Metrics())),
        base_url="http://localhost",
    ) as client:
        response = await client.get("/static/" + asset)
    assert response.status_code == 200
    assert response.headers["content-type"].split(";")[0] == expected
    assert response.headers["x-content-type-options"] == "nosniff"


async def test_history_filters_and_pagination_reach_read_model():
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(
            app=create_app(
                reader=Reader(),
                metrics=Metrics(),
            )
        ),
        base_url="http://localhost",
    ) as client:
        response = await client.get(
            "/api/dashboard/conversations?q=hello&kind=ask&status=failed&limit=20&offset=2"
        )
    assert response.status_code == 200
    assert response.json()["items"][0]["user_id"] == "9007199254740993"
    assert response.json()["filters"] == {
        "q": "hello",
        "kind": "ask",
        "status": "failed",
        "limit": 20,
        "offset": 2,
    }
    assert response.headers["cache-control"] == "no-store"


@pytest.mark.parametrize(
    "query",
    ["limit=0", "limit=101", "offset=-1", "status=made-up", "kind=delete", "q=" + "x" * 201],
)
async def test_invalid_history_queries_are_rejected(query):
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(
            app=create_app(
                reader=Reader(),
                metrics=Metrics(),
            )
        ),
        base_url="http://localhost",
    ) as client:
        assert (await client.get("/api/dashboard/conversations?" + query)).status_code == 422


async def test_unknown_task_and_unavailable_database_are_explicit():
    class Broken(Reader):
        async def conversations(self, **filters):
            raise RuntimeError("postgresql://private:secret@db")

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(
            app=create_app(
                reader=Broken(),
                metrics=Metrics(),
            )
        ),
        base_url="http://localhost",
    ) as client:
        assert (
            await client.get("/api/dashboard/tasks/00000000-0000-0000-0000-000000000001")
        ).status_code == 404
        failed = await client.get("/api/dashboard/conversations")
        assert failed.status_code == 503
        assert "secret" not in failed.text


async def test_local_dashboard_rejects_foreign_host_and_origin():
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(
            app=create_app(
                reader=Reader(),
                metrics=Metrics(),
            )
        ),
        base_url="http://localhost",
    ) as client:
        assert (
            await client.get("/api/dashboard/snapshot", headers={"Host": "evil.example"})
        ).status_code == 403
        assert (
            await client.get("/api/dashboard/snapshot", headers={"Origin": "https://evil.example"})
        ).status_code == 403
        response = await client.get("/api/dashboard/snapshot")
        assert response.status_code == 200 and response.json()["database"]["available"]


async def test_bigint_outside_postgres_bounds_is_not_sent_to_database():
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(
            app=create_app(
                reader=Reader(),
                metrics=Metrics(),
            )
        ),
        base_url="http://localhost",
    ) as client:
        assert (
            await client.get("/api/dashboard/conversations/999999999999999999999999/202")
        ).status_code == 422
