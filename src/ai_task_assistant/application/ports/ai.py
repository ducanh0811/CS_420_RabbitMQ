from dataclasses import dataclass
from typing import Protocol

from ai_task_assistant.domain.tasks import TaskKind


@dataclass(frozen=True, slots=True)
class ExecutionConfig:
    model_id: str = "fake-v1"
    prompt_version: str = "v1"
    max_output_tokens: int = 512

    def __post_init__(self) -> None:
        if not self.model_id.strip() or not self.prompt_version.strip():
            raise ValueError("Model and prompt version are required")
        if self.max_output_tokens <= 0:
            raise ValueError("Output limit must be positive")


@dataclass(frozen=True, slots=True)
class GeneratedText:
    text: str
    input_tokens: int | None = None
    output_tokens: int | None = None

    def __post_init__(self) -> None:
        if not self.text.strip():
            raise ValueError("Provider output must contain text")


class LanguageModel(Protocol):
    async def generate(self, *, prompt: str, config: ExecutionConfig) -> GeneratedText: ...


class FeatureHandler(Protocol):
    kind: TaskKind

    async def handle(self, text: str, *, config: ExecutionConfig) -> GeneratedText: ...
