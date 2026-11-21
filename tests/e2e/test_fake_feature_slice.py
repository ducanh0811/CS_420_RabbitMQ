"""In-process feature demonstration only; not the real DB/broker acceptance milestone."""

import pytest

from ai_task_assistant.adapters.outbound.llm.fake import FakeLanguageModel
from ai_task_assistant.adapters.outbound.telegram.chunking import split_text
from ai_task_assistant.application.ports.ai import ExecutionConfig
from ai_task_assistant.bootstrap.container import build_demo_registry
from ai_task_assistant.domain.tasks import TaskKind
from tests.fakes.telegram import FakeTelegramSender

pytestmark = pytest.mark.e2e


@pytest.mark.parametrize("kind", list(TaskKind))
async def test_fake_feature_can_deliver_generated_text(kind):
    model = FakeLanguageModel("result " * 1000)
    sender = FakeTelegramSender()
    output = await build_demo_registry(model).get(kind).handle("input", config=ExecutionConfig())
    for chunk in split_text(output.text):
        await sender.send_text(chat_id=202, text=chunk)
    assert len(model.calls) == (5 if kind == TaskKind.NEWS else 1)
    assert "".join(item.text for item in sender.sent) == output.text
    assert all(item.chat_id == 202 for item in sender.sent)
