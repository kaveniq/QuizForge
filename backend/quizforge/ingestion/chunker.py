import re
from bisect import bisect_right

_QUESTION_START = re.compile(
    r"^[^\S\n]*(?:(?:第[^\S\n]*)?\d+[^\S\n]*[题.、）)]|（\d+）)",
    re.MULTILINE,
)


def chunk_text(text: str, max_chars: int, overlap: int) -> list[str]:
    """Split text into bounded chunks with an exact overlap whenever available."""
    if max_chars <= 0:
        raise ValueError("max_chars 必须大于 0")
    if not 0 <= overlap < max_chars:
        raise ValueError("overlap 必须大于或等于 0 且小于 max_chars")
    if not text.strip():
        return []
    if len(text) <= max_chars:
        return [text]

    question_starts = [match.start() for match in _QUESTION_START.finditer(text)]
    paragraph_starts = [match.end() for match in re.finditer("\n", text)]
    chunks: list[str] = []
    consumed = 0
    while consumed < len(text):
        start = max(0, consumed - overlap)
        limit = start + max_chars
        if limit >= len(text):
            chunks.append(text[start:])
            break

        end = limit
        for boundaries in (question_starts, paragraph_starts):
            index = bisect_right(boundaries, limit)
            # A boundary in the overlap would repeat text without advancing.
            if index and boundaries[index - 1] > consumed:
                end = boundaries[index - 1]
                break

        chunks.append(text[start:end])
        consumed = end

    return chunks
