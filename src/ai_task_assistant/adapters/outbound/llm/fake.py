from dataclasses import dataclass

from ai_task_assistant.application.ports.ai import ExecutionConfig, GeneratedText


@dataclass(frozen=True, slots=True)
class ModelCall:
    prompt: str
    config: ExecutionConfig


class FakeLanguageModel:
    """Deterministic, inspectable provider. Never makes a paid or network call."""

    def __init__(self, response: str = "Deterministic fake response.") -> None:
        self.response = response
        self.calls: list[ModelCall] = []

    async def generate(self, *, prompt: str, config: ExecutionConfig) -> GeneratedText:
        self.calls.append(ModelCall(prompt=prompt, config=config))
        return GeneratedText(text=self.response)
