"""Disposable PDF parser process. Binary input and JSON output use pipes only."""

import io
import json
import sys

from pypdf import PdfReader

from ai_task_assistant.application.ports.documents import DocumentRejected


def main() -> None:
    try:
        data = sys.stdin.buffer.read(5 * 1024 * 1024 + 1)
        if len(data) > 5 * 1024 * 1024:
            raise DocumentRejected("This file is too large. The limit is 5 MiB.")
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            raise DocumentRejected("This PDF is encrypted. Please upload an unlocked copy.")
        if len(reader.pages) > 100:
            raise DocumentRejected("This PDF exceeds the 100 page limit. Please split it first.")
        parts = []
        length = 0
        for page in reader.pages:
            text = page.extract_text() or ""
            length += len(text) + (1 if parts else 0)
            if length > 60000:
                raise DocumentRejected(
                    "Document exceeds 60,000 text characters. Please split it first."
                )
            parts.append(text)
        text = "\n".join(parts)
        if not text.strip():
            raise DocumentRejected(
                "This PDF has no readable text (possibly scanned). OCR is not supported."
            )
        result = {"text": text}
    except DocumentRejected as exc:
        result = {"error": str(exc)}
    except Exception:
        result = {"error": "Cannot read this PDF. It may be malformed."}
    sys.stdout.buffer.write(json.dumps(result).encode("utf-8"))


if __name__ == "__main__":
    main()
