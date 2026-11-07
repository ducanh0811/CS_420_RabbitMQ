import pytest

from ai_task_assistant.adapters.outbound.llm.fake import FakeLanguageModel
from ai_task_assistant.application.ports.ai import ExecutionConfig
from ai_task_assistant.bootstrap.container import build_demo_registry
from ai_task_assistant.domain.tasks import TaskKind
from ai_task_assistant.features.ask.handler import AskHandler
from ai_task_assistant.features.registry import FeatureRegistry
from ai_task_assistant.features.summarize.handler import SummarizeHandler


@pytest.mark.parametrize(
    "kind,expected",
    [
        (TaskKind.ASK, "Question:"),
        (TaskKind.SUMMARIZE, "Summarize"),
    ],
)
async def test_feature_uses_injected_model(kind, expected):
    provider = FakeLanguageModel("expected result")
    config = ExecutionConfig(model_id="saved-model", max_output_tokens=100)
    result = await build_demo_registry(provider).get(kind).handle("source text", config=config)
    assert result.text == "expected result"
    assert len(provider.calls) == 1
    assert expected in provider.calls[0].prompt
    assert "source text" in provider.calls[0].prompt
    assert provider.calls[0].config == config


@pytest.mark.parametrize("handler_type", [AskHandler, SummarizeHandler])
async def test_empty_input_rejected_before_model_call(handler_type):
    provider = FakeLanguageModel()
    with pytest.raises(ValueError):
        await handler_type(provider).handle(" ", config=ExecutionConfig())
    assert provider.calls == []


@pytest.mark.parametrize("handler_type", [AskHandler, SummarizeHandler])
async def test_unknown_prompt_version_rejected(handler_type):
    provider = FakeLanguageModel()
    with pytest.raises(ValueError):
        await handler_type(provider).handle("text", config=ExecutionConfig(prompt_version="v2"))
    assert provider.calls == []


def test_registry_rejects_duplicate_handler():
    registry = FeatureRegistry()
    registry.register(AskHandler(FakeLanguageModel()))
    with pytest.raises(ValueError, match="already registered"):
        registry.register(AskHandler(FakeLanguageModel()))


def test_registry_rejects_missing_handler():
    with pytest.raises(ValueError, match="No handler"):
        FeatureRegistry().get(TaskKind.ASK)
