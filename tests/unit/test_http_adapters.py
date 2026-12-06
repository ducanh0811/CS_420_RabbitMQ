import json

import httpx
import pytest

from ai_task_assistant.adapters.outbound.llm.http import (
    GeminiLanguageModel,
    OpenAICompatibleLanguageModel,
)
from ai_task_assistant.adapters.outbound.telegram.client import TelegramClient
from ai_task_assistant.application.ports.ai import ExecutionConfig
from ai_task_assistant.domain.errors import PermanentProviderError, TransientProviderError


async def test_telegram_menu_advertises_file_summary_and_news():
    def respond(request):
        assert request.url.path.endswith("/setMyCommands")
        commands = json.loads(request.content)["commands"]
        assert {row["command"] for row in commands} == {
            "start",
            "help",
            "dathang",
            "thanhtoan",
            "baohanh",
            "summarize",
            "news",
            "history",
            "status",
        }
        return httpx.Response(200, json={"ok": True, "result": True})

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as http:
        await TelegramClient(http, "offline-token").set_commands()


async def test_gemini_sends_saved_limits_and_extracts_text_and_usage():
    def respond(request):
        assert request.url.path == "/v1beta/models/gemini-test:generateContent"
        assert request.headers["x-goog-api-key"] == "private-key"
        assert "private-key" not in str(request.url)
        assert json.loads(request.content) == {
            "contents": [{"role": "user", "parts": [{"text": "hello"}]}],
            "generationConfig": {"maxOutputTokens": 42},
        }
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "content": {
                            "parts": [{"text": "hidden", "thought": True}, {"text": "answer"}]
                        }
                    }
                ],
                "usageMetadata": {"promptTokenCount": 3, "candidatesTokenCount": 4},
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        result = await GeminiLanguageModel(client, "private-key").generate(
            prompt="hello", config=ExecutionConfig(model_id="gemini-test", max_output_tokens=42)
        )
    assert (result.text, result.input_tokens, result.output_tokens) == ("answer", 3, 4)


async def test_openai_sends_saved_limits_and_extracts_usage():
    def respond(request):
        assert request.url.path == "/v1/chat/completions"
        assert request.headers["authorization"] == "Bearer private-key"
        assert json.loads(request.content) == {
            "model": "chat-test",
            "messages": [{"role": "user", "content": "hello"}],
            "max_completion_tokens": 42,
        }
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": "answer"}}],
                "usage": {"prompt_tokens": 3, "completion_tokens": 4},
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        result = await OpenAICompatibleLanguageModel(
            client, "private-key", "https://api.test/v1/"
        ).generate(
            prompt="hello", config=ExecutionConfig(model_id="chat-test", max_output_tokens=42)
        )
    assert (result.text, result.input_tokens, result.output_tokens) == ("answer", 3, 4)


@pytest.mark.parametrize("provider", ["gemini", "openai", "telegram"])
@pytest.mark.parametrize(
    "status,error",
    [
        (400, PermanentProviderError),
        (401, PermanentProviderError),
        (403, PermanentProviderError),
        (429, TransientProviderError),
        (500, TransientProviderError),
    ],
)
async def test_http_errors_are_sanitized_without_hidden_retries(provider, status, error):
    calls = []

    def respond(request):
        calls.append(request)
        return httpx.Response(
            status, text="private-key secret-prompt", headers={"Retry-After": "7"}
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        with pytest.raises(error) as caught:
            if provider == "telegram":
                await TelegramClient(client, "private-key").send_text(
                    chat_id=12, text="secret-prompt"
                )
            else:
                model = (
                    GeminiLanguageModel(client, "private-key")
                    if provider == "gemini"
                    else (
                        OpenAICompatibleLanguageModel(client, "private-key", "https://api.test/v1")
                    )
                )
                await model.generate(prompt="secret-prompt", config=ExecutionConfig())
    assert len(calls) == 1
    assert "private-key" not in str(caught.value)
    assert "secret-prompt" not in str(caught.value)
    assert caught.value.__cause__ is None
    if error is TransientProviderError:
        assert caught.value.retry_after == 7


@pytest.mark.parametrize("provider", ["gemini", "openai", "telegram"])
async def test_timeouts_are_sanitized(provider):
    def respond(request):
        raise httpx.ReadTimeout("private-key", request=request)

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        with pytest.raises(TransientProviderError) as caught:
            if provider == "telegram":
                await TelegramClient(client, "private-key").send_text(chat_id=1, text="hi")
            else:
                model = (
                    GeminiLanguageModel(client, "private-key")
                    if provider == "gemini"
                    else (
                        OpenAICompatibleLanguageModel(client, "private-key", "https://api.test/v1")
                    )
                )
                await model.generate(prompt="hi", config=ExecutionConfig())
    assert "private-key" not in str(caught.value)
    assert caught.value.__cause__ is None


@pytest.mark.parametrize("provider", ["gemini", "openai", "telegram"])
@pytest.mark.parametrize("payload", [{}, {"candidates": []}, [], {"ok": True, "result": {}}])
async def test_malformed_provider_payload_is_permanent(provider, payload):
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda request: httpx.Response(200, json=payload))
    ) as client:
        with pytest.raises(PermanentProviderError):
            if provider == "telegram":
                await TelegramClient(client, "key").send_text(chat_id=1, text="hi")
            else:
                model = (
                    GeminiLanguageModel(client, "key")
                    if provider == "gemini"
                    else (OpenAICompatibleLanguageModel(client, "key", "https://api.test/v1"))
                )
                await model.generate(prompt="hi", config=ExecutionConfig())


async def test_telegram_plain_text_and_intake_methods():
    requests = []

    def respond(request):
        requests.append((request.url.path, json.loads(request.content)))
        result = {
            "sendMessage": {"message_id": 123},
            "getMe": {"id": 7, "is_bot": True},
            "getUpdates": [{"update_id": 10}],
            "getWebhookInfo": {"url": ""},
        }
        return httpx.Response(
            200, json={"ok": True, "result": result[request.url.path.rsplit("/", 1)[1]]}
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        bot = TelegramClient(client, "private-key")
        assert await bot.send_text(chat_id=9, text="<plain>") == 123
        assert await bot.get_me() == {"id": 7, "is_bot": True}
        assert await bot.get_updates(offset=11) == [{"update_id": 10}]
        assert await bot.get_webhook_info() == {"url": ""}
    assert requests[0][1] == {"chat_id": 9, "text": "<plain>"}
    assert requests[2][1] == {
        "offset": 11,
        "timeout": 25,
        "allowed_updates": ["message", "callback_query"],
    }


async def test_telegram_rate_limit_hint_from_successful_http_error_envelope():
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(
            lambda request: httpx.Response(
                200,
                json={
                    "ok": False,
                    "error_code": 429,
                    "description": "private-key",
                    "parameters": {"retry_after": 12},
                },
            )
        )
    ) as client:
        with pytest.raises(TransientProviderError) as caught:
            await TelegramClient(client, "private-key").send_text(chat_id=1, text="hi")
    assert caught.value.retry_after == 12
    assert "private-key" not in str(caught.value)


def test_transient_error_preserves_exception_args():
    error = TransientProviderError("code", 2, retry_after=3)
    assert error.args == ("code", 2)
    assert error.retry_after == 3
