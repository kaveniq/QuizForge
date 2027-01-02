from __future__ import annotations

import re
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Protocol
from unicodedata import category

from quizforge.domain.answer_format import BLANK_PLACEHOLDER, normalize_blank_placeholders

from .contracts import NormalizeConfig, NormalizeReport

# Fullwidth ASCII digits and letters -> halfwidth ASCII (keep natural Chinese punctuation intact).
_FULLWIDTH_ALNUM = str.maketrans(
    {
        **{chr(code): chr(code - 0xFEE0) for code in range(0xFF10, 0xFF1A)},  # ０-９
        **{chr(code): chr(code - 0xFEE0) for code in range(0xFF21, 0xFF3B)},  # Ａ-Ｚ
        **{chr(code): chr(code - 0xFEE0) for code in range(0xFF41, 0xFF5B)},  # ａ-ｚ
    }
)
_EXTRA_INVISIBLE = frozenset({
    "\u200b", "\u200c", "\u200d", "\u200e", "\u200f",
    "\u2060", "\ufeff", "\u00ad", "\u180e", "\ufffe", "\uffff",
})
_ABNORMAL_SPACES = re.compile(r"[\u00a0\u1680\u2000-\u200a\u202f\u205f\u3000\t]+")
_MULTI_SPACE = re.compile(r" {2,}")

# Structural patterns
QUESTION_NUMBER_PREFIX = re.compile(
    r"^(?:"
    r"第\s*(\d+)\s*题\s*[.．、:：]?"
    r"|[（(【\[]\s*(\d+)\s*[）)】\]]\s*[.．、:：]?"
    r"|(\d+)\s*[.．、)）](?!\d)"
    r")\s*"
)
CANONICAL_NUMBER = re.compile(r"^(\d+)\.\s*")
DETACHED_RANGE_LINE = re.compile(r"^\d+\s*[-~—–～]\s*\d+\s*[.．、:：\s]")
OPTION_LINE_PREFIX = re.compile(
    r"^(?:[（(【\[]\s*([A-H])\s*[）)】\]]|([A-H])\s*[.．、)）])\s*"
)
INLINE_OPTION_MARKER = re.compile(
    r"(?:(?<=^)|(?<=\s))(?:[（(【\[]\s*([A-H])\s*[）)】\]]|([A-H])[.．、)）])(?=\s*\S)"
)
SPACED_NUMBERED_BLANK = re.compile(r"(?<!^)[（(]\s+\d+\s+[）)]")

ANSWER_TAG_RE = re.compile(
    r"(?:【(?:参考|正确|标准)?答案】\s*[：:]?|(?:参考|正确|标准)?答案\s*[：:])\s*"
)
ANALYSIS_TAG_RE = re.compile(
    r"(?:【(?:答案|参考)?解析】\s*[：:]?|(?:答案|参考)?解析\s*[：:])\s*"
)
ANSWER_OR_ANALYSIS_START = re.compile(
    r"^(?:【(?:参考|正确|标准)?答案】|【(?:答案|参考)?解析】|"
    r"(?:参考|正确|标准)?答案\s*[：:]|(?:答案|参考)?解析\s*[：:]|"
    r"采分点\s*[：:]|备注\s*[：:])"
)

SECTION_TITLE_RE = re.compile(
    r"^(?:(?:第\s*[一二三四五六七八九十\d]+\s*(?:部分|大题|章|节)|"
    r"[一二三四五六七八九十]+[、.\s])\s*)?"
    r"(?:单项选择题|多项选择题|单选题|多选题|选择题|判断题|是非题|填空题|名词解释题?|简答题|主观题|客观题|问答题|论述题)"
    r"(?:\s*[（(][^（）()]*[）)])?[：:。]?$"
)
DOC_TITLE_RE = re.compile(
    r".*(?:题库|试卷|测试卷|练习题?|练习卷|习题|样本)(?:\s*[（(][^（）()]*[）)])?$"
)
_EXPLICIT_DETACHED_TITLE = (
    r"(?:参考答案|标准答案|试题答案)(?:汇总|部分|及解析|与解析)?"
    r"|答案(?:汇总|部分|及解析|与解析)"
)
DETACHED_ANSWER_HEADER_RE = re.compile(
    rf"^(?:[一二三四五六七八九十]+[、.\s]*)?"
    rf"(?:【(?:{_EXPLICIT_DETACHED_TITLE})】|(?:{_EXPLICIT_DETACHED_TITLE}))"
    rf"[：:。]?(?:\s*[（(][^（）()]*[）)])?$"
)
INLINE_DETACHED_ANSWER_PREFIX_RE = re.compile(
    rf"^(?:[一二三四五六七八九十]+[、.\s]*)?"
    rf"(?:【(?:{_EXPLICIT_DETACHED_TITLE})】\s*[：:]?|(?:{_EXPLICIT_DETACHED_TITLE})\s*[：:])\s*"
)
INLINE_ANSWER_START_RE = re.compile(
    r"^(?:【(?:参考|正确|标准)?答案】|(?:参考|正确|标准)?答案\s*[：:])"
)
BARE_CONTINUATION_PREFIX_RE = re.compile(
    r"^(?:"
    r"[（(【\[]\s*[A-H]\s*[）)】\]]"
    r"|[A-H]\s*[.．、)）]"
    r"|第\s*\d+\s*题\s*[.．、:：]?"
    r"|[（(【\[]\s*\d+\s*[）)】\]]\s*[.．、:：]?"
    r"|\d+\s*[.．、)）]"
    r")$"
)
PURE_TRAILING_RANGE_RE = re.compile(
    r"^(?:\d+\s*[-~—–～]\s*\d+\s*[.．、:：\s]\s*[A-Ha-h√×对错是否TFtf\s,，、;；/]+)+$"
)
SHORT_JUDGE_TOKEN_RE = re.compile(r"^(?:正确|错误|对|错|是|否|√|×|T|F|True|False)$", re.I)

PAGE_NUMBER_RE = re.compile(
    r"^(?:"
    r"第\s*\d+\s*页(?:\s*(?:[/／]\s*共?|共)\s*\d+\s*页?|\s*[（(]\s*共\s*\d+\s*页\s*[）)])?"
    r"|[-—–·~]\s*\d+\s*[-—–·~]"
    r"|(?:page|p\.?)\s*\d+(?:\s*(?:/|of)\s*\d+)?"
    r")$",
    re.I,
)
SLASH_PAGE_NUMBER_RE = re.compile(r"^\d{1,4}\s*/\s*\d{1,4}$")
PURE_DIGITS_RE = re.compile(r"^\d{1,4}$")
PAGINATED_MARKER_RE = re.compile(r"(第\s*\d+\s*页|page\s*\d+)", re.I)

_COMPLETE_OBJECTIVE_ANSWER_RE = re.compile(
    r"^答案：[A-H](?:[,，、;/\s]*[A-H])*$|^答案：(正确|错误|对|错|是|否|√|×|true|false|T|F)$",
    re.I,
)
_SENTENCE_END_CHARS = frozenset("。！？!?；;：:")
_RANGE_ENTRY_RE = re.compile(r"(?:^|\s)(\d+)\s*[-~—–～]\s*(\d+)\s*[.．、:：\s]\s*")
_INLINE_ANSWER_ITEM_RE = re.compile(
    r"(?:^|\s)(?:(\d+)\s*[.．、:：)）]|[（(【\[]\s*(\d+)\s*[）)】\]])\s*"
)
_INLINE_ANSWER_ITEM_START_RE = re.compile(
    r"^(?:(\d+)\s*[.．、:：)）]|[（(【\[]\s*(\d+)\s*[）)】\]])\s*"
)
_TRAILING_PAREN_ANALYSIS_RE = re.compile(
    r"[（(]\s*(?:【(?:答案|参考)?解析】|(?:答案|参考)?解析\s*[：:]?)\s*(.+?)\s*[）)]$"
)
_INLINE_ANALYSIS_SPLIT_RE = re.compile(
    r"\s*(?:【(?:答案|参考)?解析】|(?:答案|参考)?解析\s*[：:])\s*"
)


@dataclass
class CleaningLine:
    text: str
    original: str


@dataclass
class CleaningContext:
    lines: list[CleaningLine] = field(default_factory=list)
    config: NormalizeConfig = field(default_factory=NormalizeConfig)
    removed_control_chars: int = 0
    stripped_header_footer_lines: int = 0
    stripped_page_number_lines: int = 0
    stitched_lines: int = 0
    detached_answers_merged: int = 0
    detached_answers_unmatched: int = 0

    def to_report(self) -> NormalizeReport:
        return NormalizeReport(
            removed_control_chars=self.removed_control_chars,
            stripped_header_footer_lines=self.stripped_header_footer_lines,
            stripped_page_number_lines=self.stripped_page_number_lines,
            stitched_lines=self.stitched_lines,
            detached_answers_merged=self.detached_answers_merged,
            detached_answers_unmatched=self.detached_answers_unmatched,
        )


class CleaningRule(Protocol):
    name: str

    def apply(self, context: CleaningContext) -> None: ...


def _extract_section_kind(line: str) -> str | None:
    if not SECTION_TITLE_RE.fullmatch(line):
        return None
    for kind in ("单选", "多选", "判断", "是非", "填空", "名词解释", "简答", "问答", "论述", "选择"):
        if kind in line:
            return "判断" if kind == "是非" else kind
    return None


def _is_protected_from_header_footer(line: str) -> bool:
    if " | " in line:
        return True
    if SECTION_TITLE_RE.fullmatch(line) or DETACHED_ANSWER_HEADER_RE.fullmatch(line):
        return True
    if QUESTION_NUMBER_PREFIX.match(line) or DETACHED_RANGE_LINE.match(line):
        return True
    if OPTION_LINE_PREFIX.match(line):
        return True
    if ANSWER_OR_ANALYSIS_START.match(line):
        return True
    if SHORT_JUDGE_TOKEN_RE.fullmatch(line):
        return True
    return False


def _header_footer_key(line: str) -> str:
    key = PAGINATED_MARKER_RE.sub(lambda m: re.sub(r"\d+", "#", m.group(0)), line)
    return " ".join(key.split()).casefold()


def _preceding_unanswered_question_nos(lines: Sequence[CleaningLine], end_index: int) -> set[str]:
    """Return question numbers of preceding question blocks that do not yet have an inline answer."""
    unanswered: set[str] = set()
    i = 0
    while i < end_index:
        text = lines[i].text
        if SECTION_TITLE_RE.fullmatch(text):
            i += 1
            continue
        match = CANONICAL_NUMBER.match(text) or QUESTION_NUMBER_PREFIX.match(text)
        if not match:
            i += 1
            continue
        q_no = next(g for g in match.groups() if g is not None)
        j = i + 1
        has_answer = bool(ANSWER_TAG_RE.search(text))
        while j < end_index:
            nxt = lines[j].text
            if (
                CANONICAL_NUMBER.match(nxt)
                or QUESTION_NUMBER_PREFIX.match(nxt)
                or SECTION_TITLE_RE.fullmatch(nxt)
                or DETACHED_ANSWER_HEADER_RE.fullmatch(nxt)
            ):
                break
            if ANSWER_TAG_RE.search(nxt):
                has_answer = True
            j += 1
        if not has_answer:
            unanswered.add(q_no)
        i = j
    return unanswered


def _line_is_detached_continuation_item(lines: Sequence[CleaningLine], index: int) -> bool:
    """Return True if lines[index] looks like a detached answer entry rather than a new question."""
    if index >= len(lines):
        return False
    text = lines[index].text
    if _looks_like_real_question_at(lines, index):
        return False
    if _RANGE_ENTRY_RE.search(text):
        return True
    return bool(_INLINE_ANSWER_ITEM_RE.match(text))


def _looks_like_real_question_at(lines: Sequence[CleaningLine], index: int) -> bool:
    """Return True when a numbered line starts a real question (stem/options/inline answer), never an answer+analysis entry."""
    text = lines[index].text
    if not (CANONICAL_NUMBER.match(text) or QUESTION_NUMBER_PREFIX.match(text)):
        return False
    if (
        "？" in text
        or "?" in text
        or BLANK_PLACEHOLDER in text
        or " | " in text
        or ANSWER_TAG_RE.search(text) is not None
    ):
        return True
    if index + 1 < len(lines):
        nxt = lines[index + 1].text
        # Inside a detached answer section, "解析：..." belongs to the current answer entry, not a new question.
        if OPTION_LINE_PREFIX.match(nxt) or INLINE_ANSWER_START_RE.match(nxt):
            return True
    return False


def _find_section_end_for_detached(lines: Sequence[CleaningLine], start_idx: int) -> int:
    """Scan forward from a detached answer header to EOF, next detached header, or next question section."""
    end = start_idx + 1
    while end < len(lines):
        text = lines[end].text
        if DETACHED_ANSWER_HEADER_RE.fullmatch(text):
            break
        if SECTION_TITLE_RE.fullmatch(text) and _looks_like_new_question_section(lines, end):
            break
        end += 1
    return end


def _span_contains_real_question(lines: Sequence[CleaningLine], start_idx: int, end_idx: int) -> bool:
    """Return True if any line in [start_idx, end_idx) represents a new question with stem/options."""
    for pos in range(start_idx, end_idx):
        text = lines[pos].text
        if OPTION_LINE_PREFIX.match(text):
            return True
        if _looks_like_real_question_at(lines, pos):
            return True
    return False


def _split_inline_detached_answer_line(
    text: str,
    *,
    lines: Sequence[CleaningLine] | None = None,
    index: int | None = None,
) -> tuple[str, str] | None:
    """Detect an explicit detached-answer section header with inline entries on the same line."""
    match = INLINE_DETACHED_ANSWER_PREFIX_RE.match(text)
    if not match:
        return None
    header = text[:match.end()].strip()
    rest = text[match.end():].strip()
    if not rest:
        return None

    # When full line context is available, enforce section-end / document-end placement.
    if lines is not None and index is not None:
        end = _find_section_end_for_detached(lines, index)
        if _span_contains_real_question(lines, index + 1, end):
            return None

    # Range-compressed answer table (e.g. "参考答案：1-5 ABCDA" or "参考答案：1-203 AAA...").
    if _RANGE_ENTRY_RE.search(rest):
        return header, rest

    item_matches = list(_INLINE_ANSWER_ITEM_RE.finditer(rest))
    if not item_matches:
        return None

    item_nos = [m.group(1) or m.group(2) for m in item_matches if (m.group(1) or m.group(2))]
    if not item_nos:
        return None

    # Require alignment with preceding unanswered questions so single-question enumerated answers
    # are never misread or split across earlier questions.
    if lines is not None and index is not None:
        unanswered = _preceding_unanswered_question_nos(lines, index)
        if len(unanswered) < 2:
            return None
        if len(item_nos) >= 2:
            matched = {no for no in item_nos if no in unanswered}
            return (header, rest) if len(matched) >= 2 else None
        # Single inline entry on header line (e.g. "参考答案：1.A\n2.B" or "参考答案：1.A\n解析：...\n2.B").
        if item_nos[0] in unanswered and any(
            _line_is_detached_continuation_item(lines, pos) for pos in range(index + 1, end)
        ):
            return header, rest
        return None

    # Context-free fallback (only for multi-item inline tables with explicit detached section header).
    if len(item_nos) >= 2:
        return header, rest
    return None


def _is_detached_answer_header_at(lines: Sequence[CleaningLine], index: int) -> bool:
    text = lines[index].text
    if _split_inline_detached_answer_line(text, lines=lines, index=index) is not None:
        return True
    if not DETACHED_ANSWER_HEADER_RE.fullmatch(text):
        return False
    end = _find_section_end_for_detached(lines, index)
    if end <= index + 1:
        return False
    return not _span_contains_real_question(lines, index + 1, end)


class CleanControlAndWhitespaceRule:
    name = "clean_control_and_whitespace"

    def apply(self, context: CleaningContext) -> None:
        cleaned: list[CleaningLine] = []
        removed = 0
        for item in context.lines:
            chars: list[str] = []
            for ch in item.text:
                if ch in ("\n", "\t"):
                    chars.append(ch)
                elif ch in _EXTRA_INVISIBLE or category(ch) in {"Cc", "Cf"}:
                    removed += 1
                else:
                    chars.append(ch)
            text = "".join(chars).translate(_FULLWIDTH_ALNUM)
            text = _ABNORMAL_SPACES.sub(" ", text)
            text = _MULTI_SPACE.sub(" ", text).strip()
            if text:
                cleaned.append(CleaningLine(text=text, original=item.original))
        context.removed_control_chars += removed
        context.lines = cleaned


def _is_bare_continuation_target(prev_text: str) -> bool:
    return bool(BARE_CONTINUATION_PREFIX_RE.fullmatch(prev_text)) or prev_text.endswith(
        ("答案：", "答案:", "解析：", "解析:", "：", ":")
    )


class StripHeadersFootersRule:
    name = "strip_headers_footers"

    def apply(self, context: CleaningContext) -> None:
        if not context.config.strip_headers_footers:
            return

        # Pass 1: strip isolated page number lines without dropping numeric/fraction options or answers.
        without_pages: list[CleaningLine] = []
        for item in context.lines:
            prev_text = without_pages[-1].text if without_pages else ""
            is_continuation = _is_bare_continuation_target(prev_text)
            if PAGE_NUMBER_RE.fullmatch(item.text) or (
                (PURE_DIGITS_RE.fullmatch(item.text) or SLASH_PAGE_NUMBER_RE.fullmatch(item.text))
                and not is_continuation
            ):
                context.stripped_page_number_lines += 1
                continue
            without_pages.append(item)

        # Pass 2: strip repeated unprotected header/footer/watermark lines.
        # Lines immediately following a bare option/question/answer prefix are option/answer values, not watermarks.
        min_repeat = max(context.config.header_footer_min_repeat, 2)
        protected_indices: set[int] = set()
        counts: Counter[str] = Counter()
        for idx, item in enumerate(without_pages):
            prev_text = without_pages[idx - 1].text if idx > 0 else ""
            if _is_protected_from_header_footer(item.text) or _is_bare_continuation_target(prev_text):
                protected_indices.add(idx)
                continue
            counts[_header_footer_key(item.text)] += 1

        repeated = {key for key, count in counts.items() if count >= min_repeat}
        if not repeated:
            context.lines = without_pages
            return

        filtered: list[CleaningLine] = []
        for idx, item in enumerate(without_pages):
            if idx not in protected_indices and _header_footer_key(item.text) in repeated:
                context.stripped_header_footer_lines += 1
                continue
            filtered.append(item)
        context.lines = filtered


class NormalizePunctuationRule:
    name = "normalize_punctuation"

    def apply(self, context: CleaningContext) -> None:
        lines = context.lines
        for index, item in enumerate(lines):
            text = item.text

            # Keep detached answer section headers intact for MergeDetachedAnswersRule.
            if _is_detached_answer_header_at(lines, index):
                continue

            # Keep range-compressed answer lines (e.g. "1-5 ABCDA") untouched.
            if DETACHED_RANGE_LINE.match(text):
                continue

            # Normalize numbered underscore blanks and mid-line spaced numbered parenthesized blanks.
            text = normalize_blank_placeholders(text)
            text = SPACED_NUMBERED_BLANK.sub(BLANK_PLACEHOLDER, text)

            # Normalize answer and analysis tags (start or inline).
            text = ANSWER_TAG_RE.sub("答案：", text)
            text = ANALYSIS_TAG_RE.sub("解析：", text)

            # Normalize leading question number (unless it is a section title).
            if not SECTION_TITLE_RE.fullmatch(text):
                number_match = QUESTION_NUMBER_PREFIX.match(text)
                if number_match:
                    value = next(group for group in number_match.groups() if group is not None)
                    rest = text[number_match.end():].strip()
                    text = f"{value}. {rest}" if rest else f"{value}."
                else:
                    # Normalize leading option marker.
                    opt_match = OPTION_LINE_PREFIX.match(text)
                    if opt_match and not text.startswith(("答案：", "解析：")):
                        letter = opt_match.group(1) or opt_match.group(2)
                        rest = text[opt_match.end():].strip()
                        text = f"{letter}. {rest}" if rest else f"{letter}."

            # Normalize inline multi-option lines (e.g. "A、苹果 B、香蕉 C、橙子 D、梨").
            if not text.startswith(("答案：", "解析：")):
                matches = list(INLINE_OPTION_MARKER.finditer(text))
                letters = [m.group(1) or m.group(2) for m in matches]
                if len(matches) >= 2 and len(set(letters)) >= 2:
                    text = INLINE_OPTION_MARKER.sub(
                        lambda m: f"{m.group(1) or m.group(2)}. ",
                        text,
                    )
                    text = _MULTI_SPACE.sub(" ", text).strip()

            item.text = text


def _is_stitch_boundary(text: str) -> bool:
    if " | " in text:
        return True
    if (
        CANONICAL_NUMBER.match(text)
        or DETACHED_RANGE_LINE.match(text)
        or OPTION_LINE_PREFIX.match(text)
        or ANSWER_OR_ANALYSIS_START.match(text)
        or SECTION_TITLE_RE.fullmatch(text)
        or DETACHED_ANSWER_HEADER_RE.fullmatch(text)
        or _split_inline_detached_answer_line(text) is not None
    ):
        return True
    return False


def _join_stitched_text(left: str, right: str) -> str:
    # Bare markers waiting for content.
    if re.fullmatch(r"(?:\d+|[A-H])\.", left):
        return f"{left} {right}"
    if left in {"答案：", "解析："}:
        return f"{left}{right}"
    # Hyphenated English word split across lines (e.g. "proto-" + "col" -> "protocol").
    if re.search(r"[A-Za-z]-$", left) and re.match(r"^[a-z]", right):
        return f"{left[:-1]}{right}"
    # Identifier underscore split across lines.
    if re.search(r"[A-Za-z0-9]_$", left) and re.match(r"^[A-Za-z0-9]", right):
        return f"{left}{right}"
    # Space between ASCII word/punctuation tokens; direct join for CJK text.
    if re.search(r"[A-Za-z0-9,.;:)]$", left) and re.match(r"^[A-Za-z0-9(]", right):
        return f"{left} {right}"
    return f"{left}{right}"


class StitchBrokenLinesRule:
    name = "stitch_broken_lines"

    def apply(self, context: CleaningContext) -> None:
        if not context.config.stitch_broken_lines or len(context.lines) < 2:
            return

        result: list[CleaningLine] = [context.lines[0]]
        for idx in range(1, len(context.lines)):
            nxt = context.lines[idx]
            curr = result[-1]
            if self._should_stitch(curr.text, nxt.text, context.lines, idx):
                curr.text = _join_stitched_text(curr.text, nxt.text)
                curr.original = f"{curr.original}\n{nxt.original}"
                context.stitched_lines += 1
            else:
                result.append(nxt)
        context.lines = result

    @staticmethod
    def _should_stitch(left: str, right: str, lines: Sequence[CleaningLine], right_idx: int) -> bool:
        if _is_stitch_boundary(right):
            return False
        if _split_inline_detached_answer_line(right, lines=lines, index=right_idx) is not None:
            return False
        if " | " in left or SECTION_TITLE_RE.fullmatch(left) or DETACHED_ANSWER_HEADER_RE.fullmatch(left):
            return False
        if _split_inline_detached_answer_line(left, lines=lines, index=right_idx - 1) is not None:
            return False
        if DOC_TITLE_RE.fullmatch(left) and not CANONICAL_NUMBER.match(left):
            return False
        if DETACHED_RANGE_LINE.match(left):
            return False
        # Bare markers always stitch with the following non-boundary line.
        if re.fullmatch(r"(?:\d+|[A-H])\.", left) or left in {"答案：", "解析："}:
            return True
        if _COMPLETE_OBJECTIVE_ANSWER_RE.fullmatch(left):
            return False
        # Hyphenated word break.
        if re.search(r"[A-Za-z]-$", left) and re.match(r"^[a-z]", right):
            return True
        # Mid-sentence break (does not end with sentence-ending punctuation).
        if left and left[-1] not in _SENTENCE_END_CHARS:
            return True
        return False


@dataclass
class _DetachedAnswerEntry:
    question_no: str
    answer: str
    analysis: str = ""
    section_kind: str | None = None


def _split_answer_and_analysis(raw: str) -> tuple[str, str]:
    text = raw.strip()
    if text.startswith("答案："):
        text = text[len("答案："):].strip()
    # Check trailing parenthesized analysis: "A（解析：...）"
    paren_match = _TRAILING_PAREN_ANALYSIS_RE.search(text)
    if paren_match:
        return text[:paren_match.start()].strip(), paren_match.group(1).strip()
    # Check inline analysis split: "A 解析：..."
    parts = _INLINE_ANALYSIS_SPLIT_RE.split(text, maxsplit=1)
    if len(parts) == 2:
        return parts[0].strip(), parts[1].strip()
    return text, ""


def _parse_range_line(line: str, section_kind: str | None) -> list[_DetachedAnswerEntry]:
    matches = list(_RANGE_ENTRY_RE.finditer(line))
    if not matches:
        return []
    entries: list[_DetachedAnswerEntry] = []
    for idx, match in enumerate(matches):
        start_no, end_no = int(match.group(1)), int(match.group(2))
        if end_no < start_no:
            continue
        seg_end = matches[idx + 1].start() if idx + 1 < len(matches) else len(line)
        payload = line[match.end():seg_end].strip()
        expected = end_no - start_no + 1
        tokens = [tok for tok in re.split(r"[\s,，、;；/]+", payload) if tok]
        if len(tokens) == expected:
            for offset, token in enumerate(tokens):
                entries.append(_DetachedAnswerEntry(str(start_no + offset), token, "", section_kind))
            continue
        compact = re.sub(r"\s+", "", payload)
        if len(compact) == expected:
            for offset, ch in enumerate(compact):
                entries.append(_DetachedAnswerEntry(str(start_no + offset), ch, "", section_kind))
    return entries


def _parse_detached_section(
    lines: Sequence[CleaningLine],
    *,
    first_line_inline_payload: str | None = None,
) -> list[_DetachedAnswerEntry]:
    """Parse a detached answer section using a state machine.

    Numbered lines open new entries; following analysis lines ('解析：' / '【解析】') and
    non-numbered, non-section continuation lines belong to the active entry.
    """
    entries: list[_DetachedAnswerEntry] = []
    current_section: str | None = None
    current_entry: _DetachedAnswerEntry | None = None
    in_analysis = False

    for idx, item in enumerate(lines):
        text = first_line_inline_payload if idx == 0 and first_line_inline_payload is not None else item.text
        sec = _extract_section_kind(text)
        if sec is not None:
            current_section = sec
            current_entry = None
            in_analysis = False
            continue
        if idx == 0 and first_line_inline_payload is None and DETACHED_ANSWER_HEADER_RE.fullmatch(text):
            continue
        if idx > 0 and DETACHED_ANSWER_HEADER_RE.fullmatch(text):
            continue

        # Analysis line ('解析：...' or '【解析】...') belongs to the active answer entry.
        analysis_match = ANALYSIS_TAG_RE.match(text)
        if analysis_match:
            if current_entry is not None:
                extra = text[analysis_match.end():].strip()
                if extra:
                    current_entry.analysis = (
                        f"{current_entry.analysis}\n{extra}".strip()
                        if current_entry.analysis
                        else extra
                    )
                in_analysis = True
            continue

        # Range-compressed answers (e.g., "1-5 ABCDA" or "1-5 ABCDA 6-10 BCDAA").
        range_entries = _parse_range_line(text, current_section)
        if range_entries:
            entries.extend(range_entries)
            current_entry = entries[-1]
            in_analysis = False
            continue

        # Numbered answer line (single-item or inline multi-item).
        if _INLINE_ANSWER_ITEM_START_RE.match(text):
            item_matches = list(_INLINE_ANSWER_ITEM_RE.finditer(text))
            if len(item_matches) == 1:
                num = item_matches[0].group(1) or item_matches[0].group(2)
                ans, ana = _split_answer_and_analysis(text[item_matches[0].end():])
                if num and ans:
                    entry = _DetachedAnswerEntry(num, ans, ana, current_section)
                    entries.append(entry)
                    current_entry = entry
                    in_analysis = bool(ana)
            else:
                for i, match in enumerate(item_matches):
                    num = match.group(1) or match.group(2)
                    end = item_matches[i + 1].start() if i + 1 < len(item_matches) else len(text)
                    ans, ana = _split_answer_and_analysis(text[match.end():end])
                    if num and ans:
                        entry = _DetachedAnswerEntry(num, ans, ana, current_section)
                        entries.append(entry)
                        current_entry = entry
                        in_analysis = bool(ana)
            continue

        # Non-numbered, non-section continuation line belongs to the active entry.
        if current_entry is not None and text:
            if in_analysis:
                current_entry.analysis = (
                    f"{current_entry.analysis}\n{text}".strip()
                    if current_entry.analysis
                    else text
                )
            else:
                current_entry.answer = f"{current_entry.answer}\n{text}".strip()

    return entries


def _looks_like_new_question_section(lines: Sequence[CleaningLine], section_idx: int) -> bool:
    """Return True if a section header inside a detached-answer block actually starts a new question section."""
    for probe in range(section_idx + 1, min(section_idx + 5, len(lines))):
        probe_text = lines[probe].text
        if OPTION_LINE_PREFIX.match(probe_text):
            return True
        if CANONICAL_NUMBER.match(probe_text) or QUESTION_NUMBER_PREFIX.match(probe_text):
            if "？" in probe_text or "?" in probe_text or BLANK_PLACEHOLDER in probe_text:
                return True
            if probe + 1 < len(lines) and (
                OPTION_LINE_PREFIX.match(lines[probe + 1].text)
                or INLINE_ANSWER_START_RE.match(lines[probe + 1].text)
            ):
                return True
    return False


class MergeDetachedAnswersRule:
    name = "merge_detached_answers"

    def apply(self, context: CleaningContext) -> None:
        if not context.config.merge_detached_answers or not context.lines:
            return

        lines = context.lines
        answer_spans: list[tuple[int, int, str | None]] = []
        idx = 0
        while idx < len(lines):
            if _is_detached_answer_header_at(lines, idx):
                inline_pair = _split_inline_detached_answer_line(lines[idx].text, lines=lines, index=idx)
                inline_payload = inline_pair[1] if inline_pair is not None else None
                end = _find_section_end_for_detached(lines, idx)
                if (inline_payload is not None or end > idx + 1) and not _span_contains_real_question(
                    lines, idx + 1, end
                ):
                    answer_spans.append((idx, end, inline_payload))
                    idx = end
                    continue
            idx += 1

        # Also detect pure trailing range-compressed answer blocks without a header (e.g. "1-5 ABCDA").
        if not answer_spans:
            tail = len(lines)
            while tail > 0 and PURE_TRAILING_RANGE_RE.fullmatch(lines[tail - 1].text):
                tail -= 1
            if tail < len(lines) and tail > 0:
                answer_spans.append((tail, len(lines), None))

        if not answer_spans:
            return

        # Identify question blocks outside detached answer spans.
        removed_indices: set[int] = set()
        span_entries: list[tuple[int, int, list[_DetachedAnswerEntry]]] = []
        for start, end, inline_payload in answer_spans:
            parsed = _parse_detached_section(
                lines[start:end], first_line_inline_payload=inline_payload,
            )
            if parsed:
                span_entries.append((start, end, parsed))
                removed_indices.update(range(start, end))

        if not span_entries:
            return

        # Map each question block: (start_line_idx, end_line_idx, question_no, section_kind, has_answer, has_analysis).
        @dataclass
        class _QuestionSpan:
            start: int
            end: int
            question_no: str
            section_kind: str | None
            has_answer: bool
            has_analysis: bool
            appended: list[CleaningLine] = field(default_factory=list)

        q_spans: list[_QuestionSpan] = []
        current_section: str | None = None
        i = 0
        while i < len(lines):
            if i in removed_indices:
                i += 1
                continue
            sec = _extract_section_kind(lines[i].text)
            if sec is not None:
                current_section = sec
                i += 1
                continue
            match = CANONICAL_NUMBER.match(lines[i].text)
            if match:
                q_start = i
                q_no = match.group(1)
                i += 1
                while i < len(lines) and i not in removed_indices:
                    if CANONICAL_NUMBER.match(lines[i].text) or SECTION_TITLE_RE.fullmatch(lines[i].text):
                        break
                    i += 1
                block_text = "\n".join(lines[k].text for k in range(q_start, i))
                q_spans.append(
                    _QuestionSpan(
                        start=q_start,
                        end=i,
                        question_no=q_no,
                        section_kind=current_section,
                        has_answer="答案：" in block_text,
                        has_analysis="解析：" in block_text,
                    )
                )
            else:
                i += 1

        # Match each detached answer entry to the nearest preceding eligible question block.
        for span_start, _span_end, entries in span_entries:
            preceding = [q for q in q_spans if q.end <= span_start]
            for entry in entries:
                candidates = [
                    q for q in preceding
                    if q.question_no == entry.question_no and not q.has_answer
                ]
                target: _QuestionSpan | None = None
                if len(candidates) > 1 and entry.section_kind is not None:
                    same_sec = [q for q in candidates if q.section_kind == entry.section_kind]
                    if same_sec:
                        target = same_sec[-1]
                if target is None and candidates:
                    target = candidates[-1]

                if target is None:
                    context.detached_answers_unmatched += 1
                    continue

                target.has_answer = True
                target.appended.append(CleaningLine(text=f"答案：{entry.answer}", original=f"答案：{entry.answer}"))
                if entry.analysis and not target.has_analysis:
                    target.has_analysis = True
                    target.appended.append(
                        CleaningLine(text=f"解析：{entry.analysis}", original=f"解析：{entry.analysis}")
                    )
                context.detached_answers_merged += 1

        # Rebuild context.lines with backfilled answers and stripped detached answer sections.
        insertions: dict[int, list[CleaningLine]] = {
            q.end: q.appended for q in q_spans if q.appended
        }
        rebuilt: list[CleaningLine] = []
        for idx in range(len(lines)):
            if idx in insertions:
                rebuilt.extend(insertions[idx])
            if idx not in removed_indices:
                rebuilt.append(lines[idx])
        if len(lines) in insertions:
            rebuilt.extend(insertions[len(lines)])
        context.lines = rebuilt


def default_cleaning_rules() -> list[CleaningRule]:
    """Return the default ordered pluggable dirty-data cleaning rule chain."""
    return [
        CleanControlAndWhitespaceRule(),
        StripHeadersFootersRule(),
        NormalizePunctuationRule(),
        StitchBrokenLinesRule(),
        MergeDetachedAnswersRule(),
    ]


class CleaningChain:
    def __init__(self, rules: Sequence[CleaningRule] | None = None) -> None:
        self.rules: list[CleaningRule] = (
            list(rules) if rules is not None else default_cleaning_rules()
        )

    def run(self, text: str, config: NormalizeConfig | None = None) -> CleaningContext:
        normalized_newlines = text.replace("\r\n", "\n").replace("\r", "\n")
        context = CleaningContext(
            lines=[CleaningLine(text=line, original=line) for line in normalized_newlines.split("\n")],
            config=config if config is not None else NormalizeConfig(),
        )
        for rule in self.rules:
            rule.apply(context)
        return context
