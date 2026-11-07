def split_text(text: str, *, max_units: int = 4096) -> list[str]:
    """Split plain text deterministically using a conservative UTF-16 size budget.

    Preserve every character and never split an astral code point. Formatting and
    parse_mode are deliberately excluded; an HTTP adapter must send plain text.
    """
    if not 1 <= max_units <= 4096:
        raise ValueError("Chunk budget must be between 1 and 4096")
    chunks: list[str] = []
    current: list[str] = []
    used = 0
    for character in text:
        units = 2 if ord(character) > 0xFFFF else 1
        if units > max_units:
            raise ValueError("Chunk budget is too small for this character")
        if used + units > max_units:
            chunks.append("".join(current))
            current, used = [], 0
        current.append(character)
        used += units
    if current:
        chunks.append("".join(current))
    return chunks
