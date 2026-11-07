import pytest

from ai_task_assistant.application.policies.retry import RetryPolicy
from ai_task_assistant.domain.errors import PermanentProviderError, TransientProviderError


@pytest.mark.parametrize("attempt,expected", [(1, 5), (2, 30), (3, None), (4, None)])
def test_transient_errors_obey_budget(attempt, expected):
    assert (
        RetryPolicy().delay_for(error=TransientProviderError(), attempt_count=attempt) == expected
    )


@pytest.mark.parametrize("error", [PermanentProviderError(), ValueError(), RuntimeError()])
def test_unknown_or_permanent_errors_are_not_retried(error):
    assert RetryPolicy().delay_for(error=error, attempt_count=1) is None


def test_failure_requires_started_attempt():
    with pytest.raises(ValueError):
        RetryPolicy().delay_for(error=TransientProviderError(), attempt_count=0)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"max_attempts": 0},
        {"max_attempts": 4},
        {"delays": (-1, 3)},
    ],
)
def test_invalid_policy_rejected(kwargs):
    with pytest.raises(ValueError):
        RetryPolicy(**kwargs)
