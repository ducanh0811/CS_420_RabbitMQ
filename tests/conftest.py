from datetime import UTC, datetime

import pytest

from ai_task_assistant.domain.tasks import Task, TaskKind


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption("--run-integration", action="store_true", help="Use local PostgreSQL/RabbitMQ")
    parser.addoption(
        "--run-fault-injection",
        action="store_true",
        help="Temporarily stop local Compose services; requires --run-integration",
    )


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    if config.getoption("--run-integration"):
        return
    skip = pytest.mark.skip(reason="Pass --run-integration after starting Docker Compose")
    for item in items:
        if "integration" in item.keywords:
            item.add_marker(skip)


@pytest.fixture
def now() -> datetime:
    return datetime(2026, 11, 7, 0, 0, tzinfo=UTC)


@pytest.fixture
def task(now: datetime) -> Task:
    from uuid import uuid4

    return Task(
        id=uuid4(),
        user_id=101,
        chat_id=202,
        kind=TaskKind.ASK,
        input_text="What is RabbitMQ?",
        created_at=now,
    )
