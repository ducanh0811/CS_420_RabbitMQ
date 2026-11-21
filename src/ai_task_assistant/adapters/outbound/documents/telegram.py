"""Download and extract supported documents without blocking the worker loop."""

import asyncio
import json
import sys
from pathlib import PurePath

from ai_task_assistant.adapters.outbound.telegram.client import TelegramClient
from ai_task_assistant.application.ports.documents import DocumentRejected


class TelegramDocumentSource:
    def __init__(self, telegram: TelegramClient, *, parse_timeout: float = 10.0) -> None:
        self._telegram = telegram
        self._parse_timeout = parse_timeout

    async def read(self, *, file_id: str, filename: str) -> str:
        extension = PurePath(filename).suffix.lower()
        if extension not in {".txt", ".md", ".markdown", ".pdf"}:
            raise DocumentRejected(
                "Supported documents are UTF-8 TXT, Markdown (.md/.markdown), and textual PDF."
            )
        data = await self._telegram.download_file(file_id, max_bytes=5 * 1024 * 1024)
        if len(data) > 5 * 1024 * 1024:
            raise DocumentRejected("This file is too large. The limit is 5 MiB.")
        if extension == ".pdf":
            return await self._pdf(data)
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            raise DocumentRejected(
                "Please save this text document as UTF-8 and upload it again."
            ) from None
        if not text.strip():
            raise DocumentRejected(
                "This document is empty. Please upload a document containing text."
            )
        if len(text) > 60000:
            raise DocumentRejected(
                "Document exceeds 60,000 text characters. Please split it first."
            )
        return text

    async def _pdf(self, data: bytes) -> str:
        process = await asyncio.create_subprocess_exec(
            sys.executable,
            "-m",
            "ai_task_assistant.adapters.outbound.documents.pdf_parser",
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
        )
        try:
            async with asyncio.timeout(self._parse_timeout):
                output, _ = await process.communicate(data)
        except (TimeoutError, asyncio.CancelledError) as exc:
            if process.returncode is None:
                process.kill()
            await process.communicate()
            if isinstance(exc, asyncio.CancelledError):
                raise
            raise DocumentRejected(
                "This PDF took too long to read. Please split or simplify it."
            ) from None
        try:
            result = json.loads(output)
            if process.returncode != 0 or not isinstance(result, dict):
                raise ValueError
            if "error" in result:
                raise DocumentRejected(result["error"])
            text = result["text"]
            if not isinstance(text, str) or not text.strip() or len(text) > 60000:
                raise ValueError
            return text
        except (KeyError, TypeError, ValueError) as exc:
            if isinstance(exc, DocumentRejected):
                raise
            raise DocumentRejected("Cannot read this PDF. It may be malformed.") from None
