import json
from uuid import uuid4

import pytest
from pydantic import ValidationError

from ai_task_assistant.contracts.messages import (
    FailureMessage,
    NotificationMessage,
    TaskMessage,
    parse_message,
)
from ai_task_assistant.domain.tasks import TaskKind


@pytest.fixture
def message(task, now):
    return TaskMessage(
        message_id=uuid4(),
        correlation_id=task.id,
        created_at=now,
        task_id=task.id,
        task_kind=task.kind,
    )


def test_task_envelope_round_trip_and_routing(message):
    assert parse_message(message.model_dump_json()) == message
    assert message.routing_key == "task.ask.v1"
    assert "input_text" not in message.model_dump()


def test_summarize_route(message):
    assert message.model_copy(update={"task_kind": TaskKind.SUMMARIZE}).routing_key == (
        "task.summarize.v1"
    )


def test_news_adds_route_without_changing_v1_envelope(message):
    body = message.model_dump(mode="json") | {"task_kind": "news"}
    parsed = parse_message(json.dumps(body))
    assert parsed.task_kind == TaskKind.NEWS
    assert parsed.routing_key == "task.news.v1" and parsed.schema_version == 1


def test_notification_round_trip(task, now):
    message = NotificationMessage(
        message_id=uuid4(), correlation_id=task.id, created_at=now, notification_id=uuid4()
    )
    assert parse_message(message.model_dump_json()) == message
    assert message.routing_key == "telegram.send.v1"


def test_failure_round_trip(task, now):
    message = FailureMessage(
        message_id=uuid4(),
        correlation_id=task.id,
        created_at=now,
        task_id=task.id,
        error_code="provider_timeout",
    )
    assert parse_message(message.model_dump_json()) == message
    assert message.routing_key == "task.failed.v1"


@pytest.mark.parametrize(
    "change",
    [
        {"schema_version": 2},
        {"schema_version": True},
        {"schema_version": "1"},
        {"event_type": "unknown"},
        {"task_kind": "translate"},
        {"dispatch_generation": -1},
        {"dispatch_generation": True},
        {"dispatch_generation": "1"},
        {"task_id": "invalid"},
        {"created_at": "2026-11-07T00:00:00"},
        {"input_text": "must not leak into broker"},
    ],
)
def test_invalid_messages_rejected(message, change):
    body = message.model_dump(mode="json") | change
    with pytest.raises(ValidationError):
        parse_message(json.dumps(body))


def test_malformed_json_rejected():
    with pytest.raises(ValidationError):
        parse_message(b"not-json")
