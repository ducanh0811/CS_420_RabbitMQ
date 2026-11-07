from __future__ import annotations

from typing import Literal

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
    ai_provider: Literal["fake"] = "fake"
    telegram_bot_token: SecretStr = SecretStr("")


def main() -> None:
    settings = Settings()
    print(f"Configuration valid (AI provider: {settings.ai_provider}).")
