from __future__ import annotations

import re
from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field, PositiveFloat, PositiveInt, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class PlatformSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="ASSISTANT_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        hide_input_in_errors=True,
    )

    database_url: SecretStr = SecretStr(
        "postgresql+asyncpg://assistant:assistant@localhost:5432/assistant"
    )
    rabbitmq_url: SecretStr = SecretStr("amqp://assistant:assistant@localhost:5672/")
    rabbitmq_management_url: SecretStr = SecretStr("http://127.0.0.1:15672")
    max_attempts: PositiveInt = 3
    model_timeout_seconds: PositiveInt = 60
    processing_lease_seconds: PositiveInt = 90
    max_input_chars: PositiveInt = 12000
    outbox_lease_seconds: PositiveInt = 30
    publish_timeout_seconds: PositiveFloat = 5
    dispatcher_poll_seconds: PositiveFloat = 1
    dispatcher_batch_size: int = Field(default=20, ge=1, le=1000)
    recovery_batch_size: int = Field(default=100, ge=1, le=1000)
    recovery_retry_seconds: PositiveFloat = 5
    heartbeat_stale_seconds: PositiveInt = 120

    @model_validator(mode="after")
    def validate_runtime_bounds(self) -> PlatformSettings:
        if not self.rabbitmq_management_url.get_secret_value().startswith(("http://", "https://")):
            raise ValueError("Use an http or https broker management URL")
        if self.publish_timeout_seconds >= self.outbox_lease_seconds:
            raise ValueError("Publication timeout must be shorter than its outbox lease")
        if self.model_timeout_seconds >= self.processing_lease_seconds:
            raise ValueError("Model timeout must be shorter than the processing lease")
        if not self.database_url.get_secret_value().startswith("postgresql+asyncpg://"):
            raise ValueError("Use a postgresql+asyncpg database URL")
        if not self.rabbitmq_url.get_secret_value().startswith(("amqp://", "amqps://")):
            raise ValueError("Use an amqp or amqps RabbitMQ URL")
        return self


class Settings(PlatformSettings):
    ai_provider: Literal["fake", "gemini", "openai"] = "fake"
    ai_api_key: SecretStr = SecretStr("")
    ai_model: str = ""
    ai_base_url: str = "https://api.openai.com/v1"
    telegram_bot_token: SecretStr = SecretStr("")
    telegram_mode: Literal["polling", "webhook"] = "polling"
    telegram_webhook_secret: SecretStr = SecretStr("")
    notification_lease_seconds: PositiveInt = 90
    telegram_timeout_seconds: PositiveFloat = 20
    notification_max_attempts: PositiveInt = 3
    max_output_tokens: PositiveInt = 512
    max_output_chars: PositiveInt = 16000
    task_lifetime_seconds: PositiveInt = 3600
    telegram_global_interval_seconds: PositiveFloat = 0.04
    telegram_chat_interval_seconds: PositiveFloat = 1
    admission_interval_seconds: PositiveFloat = 1

    @model_validator(mode="after")
    def validate_bot_bounds(self) -> Settings:
        if self.telegram_timeout_seconds >= self.notification_lease_seconds:
            raise ValueError("Telegram timeout must be shorter than the notification lease")
        if self.task_lifetime_seconds <= self.model_timeout_seconds:
            raise ValueError("Task lifetime must be longer than the model timeout")
        try:
            url = urlsplit(self.ai_base_url)
            valid_url = (
                url.scheme in {"http", "https"}
                and bool(url.hostname)
                and not url.username
                and not url.password
                and not url.query
                and not url.fragment
            )
        except ValueError:
            valid_url = False
        if not valid_url:
            raise ValueError("Use an http or https AI base URL without credentials or query")
        return self

    def validate_role(self, role: str) -> None:
        """Require credentials only for the processes that use them."""
        if role not in {"gateway", "polling", "webhook", "worker", "notifier", "dispatcher"}:
            raise ValueError("Unknown runtime role")
        if role in {"gateway", "polling", "webhook", "notifier"}:
            if not self.telegram_bot_token.get_secret_value().strip():
                raise ValueError("Telegram bot token is required for this role")
        if role == "webhook" or (role == "gateway" and self.telegram_mode == "webhook"):
            if not re.fullmatch(
                r"[A-Za-z0-9_-]{1,256}", self.telegram_webhook_secret.get_secret_value()
            ):
                raise ValueError("A valid Telegram webhook secret is required")
        if role == "worker" and self.ai_provider != "fake":
            if not self.ai_api_key.get_secret_value().strip():
                raise ValueError("AI API key is required for a real provider")
            if not self.ai_model.strip() or self.ai_model == "fake-v1":
                raise ValueError("An AI model is required for a real provider")


def main() -> None:
    settings = Settings()
    print(f"Configuration valid (AI provider: {settings.ai_provider}).")
