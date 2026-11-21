"""Plain-text Bot API client with no implicit retries or webhook changes."""

import math

import httpx

from ai_task_assistant.domain.errors import PermanentProviderError, TransientProviderError


class TelegramClient:
    def __init__(self, client: httpx.AsyncClient, token: str) -> None:
        self._client = client
        self._base_url = f"https://api.telegram.org/bot{token}/"

    async def _call(
        self, method: str, payload: dict, *, request_timeout: float | None = None
    ) -> object:
        options = {} if request_timeout is None else {"timeout": request_timeout}
        try:
            response = await self._client.post(
                self._base_url + method, json=payload, follow_redirects=False, **options
            )
        except httpx.HTTPError:
            raise TransientProviderError("Telegram transport failed") from None
        try:
            data = response.json()
        except ValueError:
            data = {}
        if not isinstance(data, dict):
            data = {}
        code = data.get("error_code", response.status_code)
        if type(code) is not int:
            code = response.status_code
        if (
            response.status_code >= 500
            or response.status_code in {408, 429}
            or code == 429
            or code >= 500
        ):
            parameters = data.get("parameters")
            value = parameters.get("retry_after") if isinstance(parameters, dict) else None
            if value is None:
                value = response.headers.get("Retry-After")
            try:
                retry_after = float(value)
                if not math.isfinite(retry_after) or retry_after < 0:
                    retry_after = None
            except (TypeError, ValueError):
                retry_after = None
            raise TransientProviderError(
                "Telegram temporarily unavailable", retry_after=retry_after
            )
        if (
            not 200 <= response.status_code < 300
            or data.get("ok") is not True
            or "result" not in data
        ):
            raise PermanentProviderError(
                "Telegram rejected the request or returned an invalid response"
            )
        return data["result"]

    async def send_text(self, *, chat_id: int, text: str) -> int:
        if not text.strip() or sum(2 if ord(c) > 0xFFFF else 1 for c in text) > 4096:
            raise PermanentProviderError("Telegram text must fit one nonempty chunk")
        result = await self._call("sendMessage", {"chat_id": chat_id, "text": text})
        if not isinstance(result, dict) or type(result.get("message_id")) is not int:
            raise PermanentProviderError("Telegram returned an invalid message identifier")
        return result["message_id"]

    async def get_me(self) -> dict:
        result = await self._call("getMe", {})
        if not isinstance(result, dict) or type(result.get("id")) is not int:
            raise PermanentProviderError("Telegram returned an invalid bot identity")
        return result

    async def get_updates(self, *, offset: int | None, timeout: int = 25) -> list[dict]:  # noqa: ASYNC109
        # timeout is the Telegram API long-poll parameter, not a coroutine deadline.
        if timeout < 0 or timeout > 50:
            raise ValueError("Polling timeout must be between zero and 50 seconds")
        payload = {"timeout": timeout, "allowed_updates": ["message"]}
        if offset is not None:
            payload["offset"] = offset
        result = await self._call("getUpdates", payload, request_timeout=timeout + 10)
        if not isinstance(result, list) or any(not isinstance(item, dict) for item in result):
            raise PermanentProviderError("Telegram returned invalid updates")
        return result

    async def get_webhook_info(self) -> dict:
        result = await self._call("getWebhookInfo", {})
        if not isinstance(result, dict) or not isinstance(result.get("url"), str):
            raise PermanentProviderError("Telegram returned invalid webhook information")
        return result
