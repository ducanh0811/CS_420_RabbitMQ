from ai_task_assistant.application.ports.ai import ExecutionConfig, GeneratedText, LanguageModel
from ai_task_assistant.domain.tasks import TaskKind


class SummarizeHandler:
    kind = TaskKind.SUMMARIZE

    def __init__(self, model: LanguageModel) -> None:
        self._model = model

    async def handle(self, text: str, *, config: ExecutionConfig) -> GeneratedText:
        if config.prompt_version != "v1":
            raise ValueError("Unsupported summarize prompt version")
        if not text.strip():
            raise ValueError("Source text must contain text")
        return await self._model.generate(
            prompt=f"Summarize the following text, preserving the key facts.\n\nText:\n{text}",
            config=config,
        )
