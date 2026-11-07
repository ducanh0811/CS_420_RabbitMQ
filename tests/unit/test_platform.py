"""Offline checks for shared expiry rules and secret-safe platform configuration."""

import logging
from datetime import timedelta
from uuid import uuid4

import pytest
from pydantic import ValidationError

from ai_task_assistant.bootstrap.logging import JsonFormatter
from ai_task_assistant.bootstrap.settings import PlatformSettings, Settings
from ai_task_assistant.domain.errors import InvalidTransition
from ai_task_assistant.domain.notifications import Notification, NotificationStatus
from ai_task_assistant.domain.recovery import recover_notification, recover_task
from ai_task_assistant.domain.tasks import TaskStatus


@pytest.mark.parametrize(
    "budget, expected", [(1, TaskStatus.FAILED), (3, TaskStatus.RETRY_SCHEDULED)]
)
def test_task_expiry_respects_started_attempt_budget(task, now, budget, expected):
    claimed = task.claim(generation=0, now=now, lease_seconds=5, max_attempts=budget)
    recovered = recover_task(claimed, now=now + timedelta(seconds=5), max_attempts=budget)
    assert recovered.status == expected
    assert recovered.lease_token is None
    assert recovered.attempt_count == 1


def test_live_task_lease_is_not_recovered(task, now):
    claimed = task.claim(generation=0, now=now, lease_seconds=5, max_attempts=3)
    with pytest.raises(InvalidTransition):
        recover_task(claimed, now=now, max_attempts=3)


@pytest.mark.parametrize(
    "sent, budget, expected",
    [
        (False, 1, NotificationStatus.FAILED),
        (False, 3, NotificationStatus.RETRY_SCHEDULED),
        (True, 1, NotificationStatus.DELIVERED),
    ],
)
def test_notification_expiry_recognizes_completed_chunks(now, sent, budget, expected):
    pending = Notification(uuid4(), None, 202, "hello", 0)
    sending = pending.claim(generation=0, now=now, lease_seconds=5, max_attempts=budget)
    recovered = recover_notification(
        sending, now=now + timedelta(seconds=5), max_attempts=budget, all_chunks_sent=sent
    )
    assert recovered.status == expected
    assert recovered.lease_token is None


def test_notification_rejects_stale_completion(now):
    pending = Notification(uuid4(), None, 202, "hello", 0)
    sending = pending.claim(generation=0, now=now, lease_seconds=5, max_attempts=3)
    with pytest.raises(InvalidTransition):
        sending.deliver(token=uuid4(), now=now)
    with pytest.raises(InvalidTransition):
        sending.deliver(token=sending.lease_token, now=now + timedelta(seconds=5))


def test_platform_settings_do_not_depend_on_ai_provider_name():
    assert PlatformSettings(_env_file=None, ai_provider="not-configured").max_attempts == 3


def test_configuration_errors_do_not_echo_secret_input():
    with pytest.raises(ValidationError) as error:
        Settings(_env_file=None, ai_provider="sensitive-input-value")
    assert "sensitive-input-value" not in str(error.value)


def test_log_formatter_does_not_echo_arbitrary_messages_or_exceptions():
    record = logging.LogRecord("platform", logging.ERROR, __file__, 1, "private-token", (), None)
    record.event, record.error_type = "dependency_failed", "ConnectionError"
    output = JsonFormatter().format(record)
    assert "private-token" not in output
    assert "dependency_failed" in output


@pytest.mark.parametrize(
    "kwargs",
    [{"publish_timeout_seconds": 30}, {"dispatcher_batch_size": 0}, {"outbox_lease_seconds": 0}],
)
def test_invalid_platform_bounds_fail_fast(kwargs):
    with pytest.raises(ValidationError):
        PlatformSettings(_env_file=None, **kwargs)
