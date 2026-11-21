"""Dashboard SQL behavior in isolated migrated schemas."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from ai_task_assistant.adapters.outbound.postgres.dashboard import PostgresDashboardReader
from ai_task_assistant.adapters.outbound.postgres.models import (
    AttemptRow,
    ChunkRow,
    HeartbeatRow,
    NotificationRow,
    OutboxRow,
    TaskRow,
)
from tests.integration.platform_fixtures import database

pytestmark = pytest.mark.integration
NOW = datetime(2026, 11, 21, tzinfo=UTC)
BIG = 9007199254740993


def task(*, user=BIG, chat=-BIG, minutes=0, text="hello", status="queued", kind="ask"):
    return TaskRow(
        id=uuid4(),
        user_id=user,
        chat_id=chat,
        kind=kind,
        input_text=text,
        created_at=NOW + timedelta(minutes=minutes),
        model_id="fake",
        prompt_version="v1",
        status=status,
        available_at=NOW,
        result_text="answer" if status == "completed" else None,
    )


async def test_conversation_filters_match_counts_preview_and_literal_search():
    async with database() as sessions:
        older = task(text=r"literal %_\x", status="completed")
        newer = task(minutes=2, text="newest", kind="summarize")
        other = task(user=7, chat=8, minutes=1, text="literal xyz")
        async with sessions.begin() as session:
            session.add_all([older, newer, other])
        reader = PostgresDashboardReader(sessions)
        result = await reader.conversations()
        assert result["total"] == 2
        assert result["items"][0]["user_id"] == str(BIG)
        assert result["items"][0]["chat_id"] == str(-BIG)
        assert result["items"][0]["task_count"] == 2
        assert result["items"][0]["preview"] == "newest"
        filtered = await reader.conversations(q=r"%_\x", status="completed", kind="ask")
        assert filtered["total"] == 1
        assert filtered["items"][0]["task_count"] == 1
        assert filtered["items"][0]["preview"] == r"literal %_\x"
        assert (await reader.conversations(limit=1, offset=1))["items"][0]["user_id"] == "7"
        page = await reader.conversation(BIG, -BIG, limit=1)
        assert page["total"] == 2
        assert page["items"][0]["id"] == str(newer.id)
        assert (await reader.conversation(BIG, 8))["total"] == 0
        for kwargs in ({"limit": 0}, {"limit": 101}, {"offset": -1}):
            with pytest.raises(ValueError):
                await reader.conversations(**kwargs)


async def test_details_and_snapshot_use_recorded_times_without_payloads_or_join_duplicates():
    async with database() as sessions:
        row = task(status="completed", text="private prompt")
        notification_id = uuid4()
        published = NOW + timedelta(seconds=5)
        async with sessions.begin() as session:
            session.add(row)
            await session.flush()
            session.add(
                NotificationRow(
                    id=notification_id,
                    task_id=row.id,
                    chat_id=-BIG,
                    text="private answer",
                    ordinal=1,
                    status="delivered",
                    attempt_count=1,
                    available_at=NOW,
                )
            )
            session.add(
                AttemptRow(
                    task_id=row.id,
                    attempt_number=1,
                    lease_token=uuid4(),
                    started_at=NOW,
                    finished_at=NOW + timedelta(seconds=2),
                    outcome="completed",
                )
            )
            session.add(HeartbeatRow(instance_id=uuid4(), role="worker", updated_at=NOW))
            session.add(
                HeartbeatRow(
                    instance_id=uuid4(),
                    role="notifier",
                    updated_at=NOW - timedelta(seconds=121),
                )
            )
            await session.flush()
            session.add_all(
                [
                    ChunkRow(
                        notification_id=notification_id,
                        chunk_index=0,
                        text="a",
                        telegram_message_id=42,
                    ),
                    ChunkRow(notification_id=notification_id, chunk_index=1, text="b"),
                    OutboxRow(
                        id=uuid4(),
                        task_id=row.id,
                        notification_id=notification_id,
                        payload={"event_type": "notification.send", "secret": "hidden"},
                        available_at=NOW,
                        published_at=published,
                        last_error="publish_timeout",
                    ),
                    OutboxRow(id=uuid4(), task_id=row.id, payload={}, available_at=NOW),
                ]
            )
        reader = PostgresDashboardReader(sessions, clock=lambda: NOW, stale_seconds=120)
        detail = await reader.task(row.id)
        assert detail["task"]["notifications"][0]["sent_chunks"] == 1
        assert detail["task"]["notifications"][0]["total_chunks"] == 2
        assert len(detail["outbox"]) == 2
        assert all("payload" not in item for item in detail["outbox"])
        published_outbox = next(item for item in detail["outbox"] if item["published_at"])
        assert published_outbox["message_id"] == published_outbox["id"]
        assert published_outbox["event_type"] == "notification.send"
        assert published_outbox["error_code"] == "publish_timeout"
        assert len(detail["attempts"]) == 1
        assert len(detail["timeline"]) == 4
        assert published in [event["at"] for event in detail["timeline"]]
        assert await reader.task(uuid4()) is None
        snapshot = await reader.snapshot()
        assert snapshot["totals"] == {"tasks": 1, "conversations": 1, "completed": 1, "failed": 0}
        assert snapshot["pending_outbox"] == 1
        assert snapshot["tasks"]["completed"] == 1
        assert snapshot["notifications"]["delivered"] == 1
        assert snapshot["recent_tasks"][0]["delivery_status"] == "delivered"
        roles = {item["role"]: item for item in snapshot["roles"]}
        assert roles["worker"]["healthy"] is True
        assert roles["notifier"]["healthy"] is False
        assert "private prompt" not in str(snapshot)
        assert "private answer" not in str(snapshot)
        assert "hidden" not in str(snapshot)


async def test_role_instances_exclude_stale_heartbeats_after_restart():
    async with database() as sessions:
        async with sessions.begin() as session:
            session.add_all(
                [
                    HeartbeatRow(instance_id=uuid4(), role="worker", updated_at=NOW),
                    HeartbeatRow(
                        instance_id=uuid4(), role="worker", updated_at=NOW - timedelta(seconds=121)
                    ),
                    HeartbeatRow(
                        instance_id=uuid4(),
                        role="notifier",
                        updated_at=NOW - timedelta(seconds=300),
                    ),
                ]
            )
        snapshot = await PostgresDashboardReader(sessions, clock=lambda: NOW).snapshot()
        roles = {item["role"]: item for item in snapshot["roles"]}
        assert roles["worker"] == {
            "role": "worker",
            "instances": 1,
            "last_seen": NOW,
            "healthy": True,
        }
        assert roles["notifier"] == {
            "role": "notifier",
            "instances": 0,
            "last_seen": NOW - timedelta(seconds=300),
            "healthy": False,
        }


async def test_recent_feeds_are_bounded_and_history_pages_are_chronological():
    async with database() as sessions:
        rows = [task(minutes=i, text=f"input {i}") for i in range(40)]
        async with sessions.begin() as session:
            session.add_all(rows)
        reader = PostgresDashboardReader(sessions, clock=lambda: NOW)
        page = await reader.conversation(BIG, -BIG, limit=3, offset=2)
        assert page["total"] == 40
        assert [item["input_text"] for item in page["items"]] == [
            "input 35",
            "input 36",
            "input 37",
        ]
        snapshot = await reader.snapshot()
        assert len(snapshot["recent_tasks"]) == 20
        assert len(snapshot["events"]) == 30
        assert snapshot["recent_tasks"][0]["id"] == str(rows[39].id)
        assert snapshot["recent_tasks"][-1]["id"] == str(rows[20].id)
        assert snapshot["events"][0]["task_id"] == str(rows[39].id)
        assert snapshot["events"][-1]["task_id"] == str(rows[10].id)
        assert all(item["delivery_status"] is None for item in snapshot["recent_tasks"])
        assert snapshot["roles"] == [
            {"role": role, "instances": 0, "last_seen": None, "healthy": False}
            for role in ("dispatcher", "gateway", "notifier", "worker")
        ]
        assert (await reader.conversations(offset=100))["total"] == 1
        assert (await reader.conversations(offset=100))["items"] == []
        for kwargs in ({"status": "unknown"}, {"kind": "unknown"}):
            with pytest.raises(ValueError):
                await reader.conversations(**kwargs)
