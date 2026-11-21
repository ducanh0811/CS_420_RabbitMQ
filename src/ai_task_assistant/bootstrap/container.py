from ai_task_assistant.adapters.outbound.llm.fake import FakeLanguageModel
from ai_task_assistant.adapters.outbound.news.fake import FakeNewsSource
from ai_task_assistant.features.ask.handler import AskHandler
from ai_task_assistant.features.news.handler import NewsHandler
from ai_task_assistant.features.registry import FeatureRegistry
from ai_task_assistant.features.summarize.handler import SummarizeHandler


def build_demo_registry(model: FakeLanguageModel | None = None) -> FeatureRegistry:
    """Wire only the fake feature demo. Durable process wiring is still to be implemented."""
    provider = model if model is not None else FakeLanguageModel()
    registry = FeatureRegistry()
    registry.register(AskHandler(provider))
    registry.register(SummarizeHandler(provider))
    registry.register(NewsHandler(provider, FakeNewsSource()))
    return registry
