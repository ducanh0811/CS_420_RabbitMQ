import os

import pytest
from pydantic import ValidationError

from ai_task_assistant.bootstrap.settings import Settings


@pytest.fixture(autouse=True)
def isolated_settings(monkeypatch):
    for key in os.environ:
        if key.startswith("ASSISTANT_"):
            monkeypatch.delenv(key)


def test_safe_defaults_do_not_need_paid_credentials():
    settings = Settings(_env_file=None)
    assert settings.ai_provider == "fake"
    assert settings.model_timeout_seconds < settings.processing_lease_seconds


def test_environment_overrides(monkeypatch):
    monkeypatch.setenv("ASSISTANT_MAX_ATTEMPTS", "5")
    assert Settings(_env_file=None).max_attempts == 5


def test_settings_repr_redacts_secrets():
    settings = Settings(_env_file=None, telegram_bot_token="private-token")
    assert "private-token" not in repr(settings)
    assert "assistant:assistant" not in repr(settings)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"model_timeout_seconds": 90},
        {"processing_lease_seconds": 59},
        {"max_attempts": 0},
        {"max_input_chars": -1},
        {"ai_provider": "unimplemented-provider"},
        {"database_url": "sqlite:///db"},
        {"rabbitmq_url": "https://example.com"},
    ],
)
def test_invalid_runtime_configuration_rejected(kwargs):
    with pytest.raises(ValidationError):
        Settings(_env_file=None, **kwargs)
