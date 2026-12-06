"""In-process feature demonstration only; not the real DB/broker acceptance milestone."""

from uuid import uuid4

import pytest

from ai_task_assistant.adapters.outbound.llm.fake import FakeLanguageModel
from ai_task_assistant.adapters.outbound.telegram.chunking import split_text
from ai_task_assistant.application.ports.ai import ExecutionConfig
from ai_task_assistant.bootstrap.container import build_demo_registry
from ai_task_assistant.domain.commerce import (
    OrderPayload,
    PaymentMethod,
    PaymentPayload,
    WarrantyAction,
    WarrantyPayload,
)
from ai_task_assistant.domain.tasks import TaskKind
from tests.fakes.telegram import FakeTelegramSender

pytestmark = pytest.mark.e2e


def _sample_input(kind: TaskKind) -> str:
    if kind == TaskKind.ORDER:
        return OrderPayload(
            "A", 1, "Demo User", "0901234567", "123 Le Loi", PaymentMethod.COD
        ).encode()
    if kind == TaskKind.PAYMENT:
        return PaymentPayload(uuid4(), "0901234567", PaymentMethod.BANK_TRANSFER).encode()
    if kind == TaskKind.WARRANTY:
        return WarrantyPayload(uuid4(), "0901234567", WarrantyAction.SUPPORT, "Bảo hành?").encode()
    return "input"


@pytest.mark.parametrize("kind", list(TaskKind))
async def test_fake_feature_can_deliver_generated_text(kind):
    model = FakeLanguageModel("result " * 1000)
    sender = FakeTelegramSender()
    output = (
        await build_demo_registry(model)
        .get(kind)
        .handle(_sample_input(kind), config=ExecutionConfig())
    )
    for chunk in split_text(output.text):
        await sender.send_text(chat_id=202, text=chunk)
    expected_calls = (
        5
        if kind == TaskKind.NEWS
        else 0
        if kind in (TaskKind.ORDER, TaskKind.PAYMENT, TaskKind.WARRANTY)
        else 1
    )
    assert len(model.calls) == expected_calls
    assert "".join(item.text for item in sender.sent) == output.text
    assert all(item.chat_id == 202 for item in sender.sent)
