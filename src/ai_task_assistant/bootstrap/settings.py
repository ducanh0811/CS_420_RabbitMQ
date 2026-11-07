from __future__ import annotations

from typing import Literal

from pydantic import PositiveInt, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="ASSISTANT_", env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    database_url: SecretStr = SecretStr(
        "postgresql+asyncpg://assistant:assistant@localhost:5432/assistant"
    )
    rabbitmq_url: SecretStr = SecretStr("amqp://assistant:assistant@localhost:5672/")
    ai_provider: Literal["fake"] = "fake"
    telegram_bot_token: SecretStr = SecretStr("")
    max_attempts: PositiveInt = 3
    model_timeout_seconds: PositiveInt = 60
    processing_lease_seconds: PositiveInt = 90
    max_input_chars: PositiveInt = 12000

    @model_validator(mode="after")
    def validate_runtime_bounds(self) -> Settings:
        if self.model_timeout_seconds >= self.processing_lease_seconds:
            raise ValueError("Model timeout must be shorter than the processing lease")
        if not self.database_url.get_secret_value().startswith("postgresql+asyncpg://"):
            raise ValueError("Use a postgresql+asyncpg database URL")
        if not self.rabbitmq_url.get_secret_value().startswith(("amqp://", "amqps://")):
            raise ValueError("Use an amqp or amqps RabbitMQ URL")
        return self


def main() -> None:
    settings = Settings()
    print(f"Configuration valid (AI provider: {settings.ai_provider}).")
