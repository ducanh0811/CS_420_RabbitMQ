import pytest

from ai_task_assistant.adapters.outbound.telegram.chunking import split_text


@pytest.mark.parametrize("text", ["", "hello", "a" * 10000, "\U0001f680" * 3000, "a\n b " * 3000])
def test_chunks_preserve_text_and_respect_telegram_budget(text):
    chunks = split_text(text)
    assert "".join(chunks) == text
    assert all(0 < len(chunk.encode("utf-16-le")) // 2 <= 4096 for chunk in chunks)
    assert split_text(text) == chunks


def test_emoji_is_not_split_at_boundary():
    assert split_text("a\U0001f680b", max_units=2) == ["a", "\U0001f680", "b"]


@pytest.mark.parametrize("budget", [0, -1, 4097])
def test_invalid_chunk_budget_rejected(budget):
    with pytest.raises(ValueError):
        split_text("hello", max_units=budget)
