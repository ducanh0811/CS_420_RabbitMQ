"""Small, deterministic Telegram command boundary."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Command:
    name: str
    argument: str


def parse_command(text: str, *, bot_username: str) -> Command | None:
    text = text.replace("\r\n", "\n").replace("\r", "\n").strip()
    if not text.startswith("/"):
        return Command("ask", text) if text else Command("unknown", "")
    parts = text.split(maxsplit=1)
    target = parts[0][1:].split("@", maxsplit=1)
    if len(target) == 2 and target[1].casefold() != bot_username.lstrip("@").casefold():
        return None
    return Command(target[0].lower(), parts[1].strip() if len(parts) == 2 else "")
