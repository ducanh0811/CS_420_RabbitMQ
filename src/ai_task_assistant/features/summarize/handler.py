from ai_task_assistant.application.ports.ai import ExecutionConfig, GeneratedText, LanguageModel
from ai_task_assistant.application.ports.documents import (
    DocumentRejected,
    DocumentRequest,
    DocumentSource,
)
from ai_task_assistant.domain.tasks import TaskKind


class SummarizeHandler:
    kind = TaskKind.SUMMARIZE

    def __init__(self, model: LanguageModel, documents: DocumentSource | None = None) -> None:
        self._model = model
        self._documents = documents

    async def handle(self, text: str, *, config: ExecutionConfig) -> GeneratedText:
        if config.prompt_version == "file-v1":
            try:
                request = DocumentRequest.decode(text)
                if self._documents is None:
                    raise DocumentRejected(
                        "Document summaries are unavailable. Please try again later."
                    )
                text = await self._documents.read(
                    file_id=request.file_id, filename=request.filename
                )
            except DocumentRejected as exc:
                return GeneratedText(str(exc))
        elif config.prompt_version != "v1":
            raise ValueError("Unsupported summarize prompt version")
        if not text.strip():
            raise ValueError("Source text must contain text")
        return await self._model.generate(
            prompt=f"Summarize the following text, preserving the key facts.\n\nText:\n{text}",
            config=config,
        )
