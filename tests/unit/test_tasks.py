from dataclasses import replace
from datetime import datetime, timedelta
from uuid import uuid4

import pytest

from ai_task_assistant.domain.errors import InvalidTransition, StaleLease
from ai_task_assistant.domain.tasks import Task, TaskStatus


def claim(task: Task, now: datetime) -> Task:
    return task.claim(generation=0, now=now, lease_seconds=90, max_attempts=3)


def test_claim_and_complete(task, now):
    processing = claim(task, now)
    completed = processing.complete(token=processing.lease_token, result_text="Answer", now=now)
    assert completed.status == TaskStatus.COMPLETED
    assert completed.result_text == "Answer"
    assert completed.attempt_count == 1
    assert completed.lease_token is None and completed.lease_until is None
    assert task.status == TaskStatus.QUEUED  # immutable snapshots


@pytest.mark.parametrize("user_id,chat_id", [(999, 202), (101, 999), (999, 999)])
def test_ownership_requires_both_user_and_chat(task, user_id, chat_id):
    assert not task.belongs_to(user_id=user_id, chat_id=chat_id)


def test_owner_can_read(task):
    assert task.belongs_to(user_id=101, chat_id=202)


def test_old_generation_cannot_claim(task, now):
    with pytest.raises(StaleLease):
        task.claim(generation=1, now=now, lease_seconds=90, max_attempts=3)


def test_processing_duplicate_cannot_claim(task, now):
    with pytest.raises(InvalidTransition):
        claim(claim(task, now), now)


@pytest.mark.parametrize("offset", [90, 91])
def test_expired_lease_cannot_complete(task, now, offset):
    processing = claim(task, now)
    with pytest.raises(StaleLease):
        processing.complete(
            token=processing.lease_token, result_text="Late", now=now + timedelta(seconds=offset)
        )


def test_wrong_token_cannot_write(task, now):
    with pytest.raises(StaleLease):
        claim(task, now).complete(token=uuid4(), result_text="Stale", now=now)


def test_retry_increments_generation_and_preserves_attempt_count(task, now):
    processing = claim(task, now)
    retry = processing.schedule_retry(token=processing.lease_token, now=now, max_attempts=3)
    assert retry.status == TaskStatus.RETRY_SCHEDULED
    assert retry.dispatch_generation == 1 and retry.attempt_count == 1
    with pytest.raises(StaleLease):
        retry.claim(generation=0, now=now, lease_seconds=90, max_attempts=3)
    second = retry.claim(generation=1, now=now, lease_seconds=90, max_attempts=3)
    assert second.attempt_count == 2
    assert second.lease_token != processing.lease_token


def test_exhausted_task_must_fail(task, now):
    processing = claim(replace(task, attempt_count=2), now)
    with pytest.raises(InvalidTransition):
        processing.schedule_retry(token=processing.lease_token, now=now, max_attempts=3)
    failed = processing.fail(token=processing.lease_token, error_code="provider_timeout", now=now)
    assert failed.status == TaskStatus.FAILED
    assert failed.error_code == "provider_timeout"
    with pytest.raises(InvalidTransition):
        claim(failed, now)


def test_completed_task_cannot_be_recomputed(task, now):
    processing = claim(task, now)
    done = processing.complete(token=processing.lease_token, result_text="Saved", now=now)
    with pytest.raises(InvalidTransition):
        claim(done, now)


@pytest.mark.parametrize(
    "change",
    [
        {"input_text": " "},
        {"created_at": datetime(2026, 1, 1)},
        {"attempt_count": -1},
        {"dispatch_generation": -1},
        {"status": TaskStatus.PROCESSING},
        {"status": TaskStatus.COMPLETED},
        {"lease_token": uuid4()},
    ],
)
def test_invalid_task_snapshots_rejected(task, change):
    with pytest.raises(ValueError):
        replace(task, **change)


def test_claim_rejects_exhausted_budget(task, now):
    with pytest.raises(InvalidTransition):
        claim(replace(task, attempt_count=3), now)


def test_empty_result_cannot_be_saved(task, now):
    processing = claim(task, now)
    with pytest.raises(ValueError):
        processing.complete(token=processing.lease_token, result_text=" ", now=now)
