"""Plain-text Bot API client with no implicit retries or webhook changes."""

import math
import re

import httpx

from ai_task_assistant.application.ports.documents import DocumentRejected
from ai_task_assistant.domain.commerce import extract_inline_keyboard
from ai_task_assistant.domain.errors import PermanentProviderError, TransientProviderError


class TelegramClient:
    def __init__(self, client: httpx.AsyncClient, token: str) -> None:
        self._client = client
        self._base_url = f"https://api.telegram.org/bot{token}/"
        self._file_url = f"https://api.telegram.org/file/bot{token}/"

    async def download_file(self, file_id: str, *, max_bytes: int = 5 * 1024 * 1024) -> bytes:
        if max_bytes <= 0:
            raise ValueError("Download limit must be positive")
        result = await self._call("getFile", {"file_id": file_id})
        path = result.get("file_path") if isinstance(result, dict) else None
        if (
            not isinstance(path, str)
            or not re.fullmatch(r"[A-Za-z0-9_./-]+", path)
            or any(part in {"", ".", ".."} for part in path.split("/"))
        ):
            raise PermanentProviderError("Telegram returned an invalid file path")
        size = result.get("file_size")
        if type(size) is int and size > max_bytes:
            raise DocumentRejected("This file is too large. The limit is 5 MiB.")
        try:
            async with self._client.stream(
                "GET", self._file_url + path, follow_redirects=False
            ) as response:
                if response.status_code >= 500 or response.status_code in {408, 429}:
                    raise TransientProviderError("Telegram file download temporarily unavailable")
                if not 200 <= response.status_code < 300:
                    raise PermanentProviderError("Telegram rejected the file download")
                chunks = bytearray()
                async for chunk in response.aiter_bytes():
                    if len(chunks) + len(chunk) > max_bytes:
                        raise DocumentRejected("This file is too large. The limit is 5 MiB.")
                    chunks.extend(chunk)
                return bytes(chunks)
        except httpx.HTTPError:
            raise TransientProviderError("Telegram file download transport failed") from None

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
        visible_text, reply_markup = extract_inline_keyboard(text)
        if (
            not visible_text.strip()
            or sum(2 if ord(c) > 0xFFFF else 1 for c in visible_text) > 4096
        ):
            raise PermanentProviderError("Telegram text must fit one nonempty chunk")
        payload: dict[str, object] = {"chat_id": chat_id, "text": visible_text}
        if reply_markup is not None:
            payload["reply_markup"] = reply_markup
        result = await self._call("sendMessage", payload)
        if not isinstance(result, dict) or type(result.get("message_id")) is not int:
            raise PermanentProviderError("Telegram returned an invalid message identifier")
        return result["message_id"]

    async def answer_callback_query(self, callback_query_id: str) -> None:
        await self._call("answerCallbackQuery", {"callback_query_id": callback_query_id})

    async def get_me(self) -> dict:
        result = await self._call("getMe", {})
        if not isinstance(result, dict) or type(result.get("id")) is not int:
            raise PermanentProviderError("Telegram returned an invalid bot identity")
        return result

    async def set_commands(self) -> None:
        commands = [
            ("start", "Bắt đầu trò chuyện"),
            ("help", "Hướng dẫn sử dụng"),
            ("dathang", "Đặt hàng Sản Phẩm A-H"),
            ("thanhtoan", "Xác nhận thanh toán đơn hàng"),
            ("baohanh", "Tra cứu đơn theo SĐT & bảo hành"),
            ("summarize", "Tóm tắt file TXT, Markdown hoặc PDF"),
            ("news", "Tóm tắt 5 bài BBC theo chủ đề"),
            ("history", "Lịch sử tác vụ của bạn"),
            ("status", "Trạng thái tác vụ theo UUID"),
        ]
        result = await self._call(
            "setMyCommands",
            {"commands": [{"command": name, "description": text} for name, text in commands]},
        )
        if result is not True:
            raise PermanentProviderError("Telegram rejected command menu configuration")

    async def get_updates(self, *, offset: int | None, timeout: int = 25) -> list[dict]:  # noqa: ASYNC109
        # timeout is the Telegram API long-poll parameter, not a coroutine deadline.
        if timeout < 0 or timeout > 50:
            raise ValueError("Polling timeout must be between zero and 50 seconds")
        payload = {"timeout": timeout, "allowed_updates": ["message", "callback_query"]}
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
