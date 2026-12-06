import asyncio
import json

import httpx

from ai_task_assistant.adapters.outbound.rabbitmq.management import RabbitManagementReader
from ai_task_assistant.application.monitoring.snapshots import SnapshotMonitor


class Reader:
    async def snapshot(self):
        return {"tasks": {"completed": 4}, "events": []}


class Metrics:
    async def snapshot(self):
        return {"queues": [{"name": "ai.text.q", "ready": 2}]}


async def test_monitor_preserves_one_source_when_another_fails():
    class Broken:
        async def snapshot(self):
            raise RuntimeError("amqp://private:secret@internal")

    monitor = SnapshotMonitor(Reader(), Broken())
    result = await monitor.sample()
    assert result["database"]["available"] is True
    assert result["database"]["tasks"]["completed"] == 4
    assert result["rabbitmq"]["available"] is False
    assert "secret" not in json.dumps(result) and "queues" not in result["rabbitmq"]


async def test_sse_uses_shared_snapshots_and_releases_subscriber_on_disconnect():
    monitor = SnapshotMonitor(Reader(), Metrics())
    await monitor.sample()
    stream = monitor.events()
    first = await anext(stream)
    assert "event: snapshot\n" in first and '"completed":4' in first
    assert monitor.subscribers == 1
    await stream.aclose()
    assert monitor.subscribers == 0


async def test_management_reads_three_known_queues_without_consuming():
    requests = []

    def handle(request):
        requests.append(request)
        return httpx.Response(
            200,
            json={
                "messages_ready": 2,
                "messages_unacknowledged": 1,
                "consumers": 3,
                "state": "running",
                "message_stats": {
                    "publish_details": {"rate": 1.5},
                    "deliver_get_details": {"rate": 2},
                    "ack_details": {"rate": 1},
                },
                "arguments": {"sensitive": "must not appear"},
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        reader = RabbitManagementReader(
            client, "http://localhost:15672", "amqp://user:pass@localhost/"
        )
        result = await reader.snapshot()
    assert len(requests) == 6 and all(r.method == "GET" for r in requests)
    assert {r.url.path.rsplit("/", 1)[-1] for r in requests} == {
        "ai.text.q",
        "service.order.q",
        "service.payment.q",
        "service.warranty.q",
        "telegram.send.q",
        "assistant.failed.q",
    }
    assert all("/get" not in r.url.path for r in requests)
    assert result["queues"][0]["ready"] == 2
    assert result["queues"][0]["unacked"] == 1
    assert result["queues"][0]["publish_rate"] == 1.5
    assert "sensitive" not in json.dumps(result) and "pass" not in json.dumps(result)


async def test_missing_management_fields_remain_unknown():
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(
            lambda request: httpx.Response(200, json={"state": "running"}),
        )
    ) as client:
        result = await RabbitManagementReader(
            client, "http://localhost:15672", "amqp://u:p@localhost/"
        ).snapshot()
    assert result["queues"][0]["ready"] is None
    assert result["queues"][0]["publish_rate"] is None


async def test_management_http_failure_is_sanitized_by_monitor():
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(
            lambda request: httpx.Response(401, json={"reason": "private"}),
        )
    ) as client:
        reader = RabbitManagementReader(client, "http://localhost:15672", "amqp://u:p@localhost/")
        result = await SnapshotMonitor(Reader(), reader).sample()
    assert result["rabbitmq"] == {"available": False, "error": "rabbitmq_unavailable"}


async def test_monitor_timeout_does_not_hang_other_sources():
    class Hanging:
        async def snapshot(self):
            await asyncio.Event().wait()

    result = await SnapshotMonitor(Hanging(), Metrics(), timeout_seconds=0.01).sample()
    assert not result["database"]["available"] and result["rabbitmq"]["available"]


async def test_recorded_timestamps_are_valid_json_in_cached_sse():
    from datetime import UTC, datetime

    class Dates(Reader):
        async def snapshot(self):
            return {"events": [{"at": datetime(2026, 11, 21, tzinfo=UTC), "id": "saved-event"}]}

    monitor = SnapshotMonitor(Dates(), Metrics())
    await monitor.sample()
    stream = monitor.events()
    event = await anext(stream)
    data = json.loads(event.split("data: ", 1)[1])
    assert data["database"]["events"][0]["at"] == "2026-11-21T00:00:00+00:00"
    await stream.aclose()
