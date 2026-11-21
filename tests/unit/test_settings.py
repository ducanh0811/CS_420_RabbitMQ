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


@pytest.mark.parametrize("role", ["gateway", "polling", "webhook", "notifier"])
def test_telegram_roles_require_token(role):
    with pytest.raises(ValueError, match="Telegram bot token"):
        Settings(_env_file=None).validate_role(role)


def test_real_worker_requires_credentials_and_model():
    settings = Settings(_env_file=None, ai_provider="gemini")
    with pytest.raises(ValueError, match="AI API key"):
        settings.validate_role("worker")
    with pytest.raises(ValueError, match="AI model"):
        Settings(_env_file=None, ai_provider="gemini", ai_api_key="private-key").validate_role(
            "worker"
        )
    Settings(
        _env_file=None, ai_provider="gemini", ai_api_key="private-key", ai_model="gemini-test"
    ).validate_role("worker")


def test_fake_worker_and_dispatcher_need_no_credentials():
    Settings(_env_file=None).validate_role("worker")
    Settings(_env_file=None).validate_role("dispatcher")


@pytest.mark.parametrize(
    "kwargs",
    [
        {"telegram_timeout_seconds": 90},
        {"notification_lease_seconds": 20},
        {"notification_max_attempts": 0},
        {"max_output_tokens": 0},
        {"max_output_chars": 0},
        {"task_lifetime_seconds": 60},
        {"telegram_global_interval_seconds": 0},
        {"telegram_chat_interval_seconds": -1},
        {"admission_interval_seconds": -1},
        {"ai_base_url": "file:///tmp/key"},
        {"ai_base_url": "https://user:secret@api.test/v1"},
    ],
)
def test_bot_settings_reject_unsafe_runtime_bounds(kwargs):
    with pytest.raises(ValidationError):
        Settings(_env_file=None, **kwargs)


def test_webhook_role_requires_valid_secret():
    with pytest.raises(ValueError, match="webhook secret"):
        Settings(_env_file=None, telegram_mode="webhook", telegram_bot_token="token").validate_role(
            "gateway"
        )
    Settings(
        _env_file=None,
        telegram_mode="webhook",
        telegram_bot_token="token",
        telegram_webhook_secret="valid_secret-123",
    ).validate_role("gateway")


def test_provider_secrets_are_redacted():
    settings = Settings(
        _env_file=None, ai_api_key="private-ai-key", telegram_webhook_secret="private-secret"
    )
    assert "private-ai-key" not in repr(settings)
    assert "private-secret" not in repr(settings)
