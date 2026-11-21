"""Worker-side document requests and extraction boundary."""

import json
from dataclasses import dataclass
from typing import Protocol


class DocumentRejected(ValueError):
    """A sanitized explanation safe to return to the document owner."""


@dataclass(frozen=True, slots=True)
class DocumentRequest:
    file_id: str
    filename: str

    def __post_init__(self) -> None:
        if (
            not isinstance(self.file_id, str)
            or not self.file_id.strip()
            or len(self.file_id) > 1024
            or not isinstance(self.filename, str)
            or not self.filename.strip()
            or len(self.filename) > 255
        ):
            raise DocumentRejected("Invalid document request. Please attach the file again.")

    def encode(self) -> str:
        return json.dumps({"file_id": self.file_id, "filename": self.filename})

    @classmethod
    def decode(cls, value: str) -> "DocumentRequest":
        try:
            data = json.loads(value)
            if not isinstance(data, dict) or set(data) != {"file_id", "filename"}:
                raise ValueError
            return cls(**data)
        except (TypeError, ValueError):
            raise DocumentRejected(
                "Invalid document request. Please attach the file again."
            ) from None


class DocumentSource(Protocol):
    async def read(self, *, file_id: str, filename: str) -> str: ...
