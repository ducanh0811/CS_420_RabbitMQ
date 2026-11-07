from ai_task_assistant.application.ports.ai import ExecutionConfig, GeneratedText, LanguageModel
from ai_task_assistant.domain.tasks import TaskKind


class AskHandler:
    kind = TaskKind.ASK

    def __init__(self, model: LanguageModel) -> None:
        self._model = model

    async def handle(self, text: str, *, config: ExecutionConfig) -> GeneratedText:
        if config.prompt_version != "v1":
            raise ValueError("Unsupported ask prompt version")
        if not text.strip():
            raise ValueError("Question must contain text")
        return await self._model.generate(
            prompt=f"Answer this standalone question clearly.\n\nQuestion:\n{text}", config=config
        )
