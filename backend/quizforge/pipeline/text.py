from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass

from .cleaner import (
    CANONICAL_NUMBER,
    CleaningChain,
    CleaningRule,
    DOC_TITLE_RE,
    QUESTION_NUMBER_PREFIX,
    SECTION_TITLE_RE,
)
from .contracts import NormalizeConfig, NormalizeReport

# Public pattern preserved for callers and rule parser matching normalized or raw numbered lines.
NUMBER = QUESTION_NUMBER_PREFIX
_SENTENCE_BREAK = re.compile(r"[。！？；]|[.!?;](?=\s|$)")
_CLAUSE_BREAK = re.compile(r"[，,、]")
_ASCII_TOKEN_CHAR = re.compile(r"[A-Za-z0-9_]")


@dataclass(frozen=True)
class Fragment:
    text: str
    original: str


@dataclass(frozen=True)
class NormalizeOutput:
    fragments: list[Fragment]
    canonical_text: str
    report: NormalizeReport


def normalize_document(
    text: str,
    config: NormalizeConfig | None = None,
    rules: Sequence[CleaningRule] | None = None,
) -> NormalizeOutput:
    """Run the pluggable cleaning chain and group lines into atomic question fragments."""
    context = CleaningChain(rules).run(text, config)
    parts: list[Fragment] = []
    lines: list[str] = []
    originals: list[str] = []

    for item in context.lines:
        if SECTION_TITLE_RE.fullmatch(item.text):
            if not parts and lines and all(DOC_TITLE_RE.fullmatch(s) for s in lines):
                lines, originals = [], []
            elif lines:
                parts.append(Fragment("\n".join(lines), "\n".join(originals)))
                lines, originals = [], []
            continue
        if CANONICAL_NUMBER.match(item.text):
            if not parts and lines and all(DOC_TITLE_RE.fullmatch(s) for s in lines):
                lines, originals = [], []
            elif lines:
                parts.append(Fragment("\n".join(lines), "\n".join(originals)))
                lines, originals = [], []
        lines.append(item.text)
        originals.append(item.original)

    if lines:
        if not parts and all(DOC_TITLE_RE.fullmatch(s) for s in lines):
            pass
        else:
            parts.append(Fragment("\n".join(lines), "\n".join(originals)))

    canonical_text = "\n\n".join(fragment.text for fragment in parts if fragment.text.strip())
    return NormalizeOutput(
        fragments=parts,
        canonical_text=canonical_text,
        report=context.to_report(),
    )


def normalize(text: str, config: NormalizeConfig | None = None) -> list[Fragment]:
    """Keep the original text beside each normalized question or unnumbered preamble."""
    return normalize_document(text, config).fragments


def _choose_clean_split_end(text: str, start: int, limit: int) -> int:
    """Find a zero-overlap boundary without slicing ASCII words or identifiers."""
    hard_end = min(start + limit, len(text))
    if hard_end >= len(text):
        return len(text)

    window = text[start:hard_end]

    # 1. Prefer newline boundary.
    nl = window.rfind("\n")
    if nl > 0:
        return start + nl + 1

    # 2. Prefer sentence-ending punctuation.
    sentence_ends = [m.end() for m in _SENTENCE_BREAK.finditer(window)]
    if sentence_ends:
        return start + sentence_ends[-1]

    # 3. Prefer clause punctuation.
    clause_ends = [m.end() for m in _CLAUSE_BREAK.finditer(window)]
    if clause_ends:
        return start + clause_ends[-1]

    # 4. Prefer whitespace so words/identifiers are never sliced in half.
    ws = window.rfind(" ")
    if ws > 0:
        return start + ws + 1

    # 5. Never bisect an unbroken ASCII word/identifier: extend to its end (and trailing space if any).
    if (
        hard_end < len(text)
        and _ASCII_TOKEN_CHAR.fullmatch(text[hard_end - 1])
        and _ASCII_TOKEN_CHAR.fullmatch(text[hard_end])
    ):
        cursor = hard_end
        while cursor < len(text) and _ASCII_TOKEN_CHAR.fullmatch(text[cursor]):
            cursor += 1
        if cursor < len(text) and text[cursor] == " ":
            cursor += 1
        return cursor

    return hard_end


def _split_oversized(item: Fragment, limit: int) -> list[list[Fragment]]:
    """Split an oversized unnumbered fragment with 0 overlap on newline/sentence/word boundaries."""
    text = item.text
    original = item.original
    total_len = max(len(text), 1)
    windows: list[list[Fragment]] = []
    start = 0
    while start < len(text):
        end = _choose_clean_split_end(text, start, limit)
        if end <= start:
            end = min(start + limit, len(text))
        piece = text[start:end]
        if piece:
            orig_start = int(start * len(original) / total_len)
            orig_end = max(orig_start + 1, int(end * len(original) / total_len))
            source = original[orig_start:orig_end].strip() or original[:1]
            windows.append([Fragment(piece, source)])
        start = end
    return windows


def chunk(fragments: list[Fragment], max_chars: int, overlap: int = 0) -> list[list[Fragment]]:
    """Pack whole atomic questions with 0 overlap between chunks.

    Numbered questions are never split even when exceeding max_chars; oversized
    unnumbered text is split on newline/sentence/word boundaries with 0 overlap.
    """
    if max_chars <= 0 or not 0 <= overlap < max_chars:
        raise ValueError("切块长度必须大于重叠长度")
    chunks: list[list[Fragment]] = []
    current: list[Fragment] = []
    length = 0
    for item in fragments:
        if current and length + 1 + len(item.text) > max_chars:
            chunks.append(current)
            current, length = [], 0
        if len(item.text) > max_chars:
            if CANONICAL_NUMBER.match(item.text) or QUESTION_NUMBER_PREFIX.match(item.text):
                chunks.append([item])
            else:
                chunks.extend(_split_oversized(item, max_chars))
            continue
        length += len(item.text) + bool(current)
        current.append(item)
    if current:
        chunks.append(current)
    return chunks
