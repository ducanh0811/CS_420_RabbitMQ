from ai_task_assistant.application.ports.ai import FeatureHandler
from ai_task_assistant.domain.tasks import TaskKind


class FeatureRegistry:
    def __init__(self) -> None:
        self._handlers: dict[TaskKind, FeatureHandler] = {}

    def register(self, handler: FeatureHandler) -> None:
        if handler.kind in self._handlers:
            raise ValueError(f"Handler already registered for {handler.kind}")
        self._handlers[handler.kind] = handler

    def get(self, kind: TaskKind) -> FeatureHandler:
        try:
            return self._handlers[kind]
        except KeyError:
            raise ValueError(f"No handler registered for {kind}") from None
