"""Single-call HTTP providers; retries belong to the application budget."""

import math
from urllib.parse import quote, urlsplit

import httpx

from ai_task_assistant.application.ports.ai import ExecutionConfig, GeneratedText
from ai_task_assistant.domain.errors import PermanentProviderError, TransientProviderError


def _retry_after(value: object) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) and number >= 0 else None


async def _post(client: httpx.AsyncClient, url: str, *, headers: dict, payload: dict) -> dict:
    try:
        response = await client.post(url, headers=headers, json=payload, follow_redirects=False)
    except httpx.HTTPError:
        raise TransientProviderError("AI transport failed") from None
    if (
        response.status_code == 429
        or response.status_code in {408, 425}
        or response.status_code >= 500
    ):
        raise TransientProviderError(
            "AI provider temporarily unavailable",
            retry_after=_retry_after(response.headers.get("Retry-After")),
        )
    if not 200 <= response.status_code < 300:
        raise PermanentProviderError("AI provider rejected the request")
    try:
        data = response.json()
    except ValueError:
        raise PermanentProviderError("AI provider returned invalid JSON") from None
    if not isinstance(data, dict):
        raise PermanentProviderError("AI provider returned an invalid response")
    return data


def _tokens(value: object) -> int | None:
    return value if type(value) is int and value >= 0 else None


class GeminiLanguageModel:
    def __init__(self, client: httpx.AsyncClient, api_key: str) -> None:
        self._client, self._api_key = client, api_key

    async def generate(self, *, prompt: str, config: ExecutionConfig) -> GeneratedText:
        model = quote(config.model_id.removeprefix("models/"), safe="")
        data = await _post(
            self._client,
            f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
            headers={"x-goog-api-key": self._api_key},
            payload={
                "contents": [{"role": "user", "parts": [{"text": prompt}]}],
                "generationConfig": {"maxOutputTokens": config.max_output_tokens},
            },
        )
        try:
            parts = data["candidates"][0]["content"]["parts"]
            text = "".join(
                part["text"] for part in parts if "text" in part and not part.get("thought")
            )
            usage = data.get("usageMetadata") or {}
            return GeneratedText(
                text,
                _tokens(usage.get("promptTokenCount")),
                _tokens(usage.get("candidatesTokenCount")),
            )
        except (KeyError, IndexError, TypeError, AttributeError, ValueError):
            raise PermanentProviderError("AI provider returned no usable text") from None


class OpenAICompatibleLanguageModel:
    def __init__(self, client: httpx.AsyncClient, api_key: str, base_url: str) -> None:
        try:
            url = urlsplit(base_url)
            valid = (
                url.scheme in {"http", "https"}
                and url.hostname
                and not url.username
                and not url.password
                and not url.query
                and not url.fragment
            )
        except ValueError:
            valid = False
        if not valid:
            raise ValueError("Invalid AI base URL")
        self._client, self._api_key = client, api_key
        self._url = base_url.rstrip("/") + "/chat/completions"

    async def generate(self, *, prompt: str, config: ExecutionConfig) -> GeneratedText:
        data = await _post(
            self._client,
            self._url,
            headers={"Authorization": f"Bearer {self._api_key}"},
            payload={
                "model": config.model_id,
                "messages": [{"role": "user", "content": prompt}],
                "max_completion_tokens": config.max_output_tokens,
            },
        )
        try:
            text = data["choices"][0]["message"]["content"]
            usage = data.get("usage") or {}
            return GeneratedText(
                text, _tokens(usage.get("prompt_tokens")), _tokens(usage.get("completion_tokens"))
            )
        except (KeyError, IndexError, TypeError, AttributeError, ValueError):
            raise PermanentProviderError("AI provider returned no usable text") from None
