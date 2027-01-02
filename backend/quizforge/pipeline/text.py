import re
from dataclasses import dataclass
from unicodedata import category

NUMBER = re.compile(r"^(?:第\s*(\d+)\s*题[.:、]?|\((\d+)\)[.、]?|(\d+)\s*[.)、])(?!\d)\s*")
_PAGE = re.compile(
    r"(?:第\s*\d+\s*页(?:\s*[/共]\s*\d+\s*页?)?|[-—]\s*\d+\s*[-—]|page\s*\d+(?:\s*(?:/|of)\s*\d+)?)",
    re.I,
)
_SECTION = re.compile(
    r"(?:[一二三四五六七八九十]+[、.] *)?(?:单项选择|多项选择|单选|多选|判断|填空|名词解释|简答)题?(?:\([^()]*\))?[:。]?"
)
_TITLE = re.compile(r".*(?:题库|试卷|测试卷|练习题?|练习卷|习题|样本)(?:\([^()]*\))?$")
_WIDTH = str.maketrans({chr(i): chr(i - 0xFEE0) for i in range(0xFF01, 0xFF5F)})


@dataclass(frozen=True)
class Fragment:
    text: str
    original: str


def normalize(text: str) -> list[Fragment]:
    """Keep the original text beside each normalized question or unnumbered preamble."""
    parts: list[Fragment] = []
    lines: list[str] = []
    originals: list[str] = []
    for original in text.splitlines():
        line = original.translate(_WIDTH).replace("\t", " ")
        line = "".join(ch for ch in line if category(ch) not in {"Cc", "Cf"})
        line = " ".join(line.split())
        if not line or _PAGE.fullmatch(line) or _SECTION.fullmatch(line):
            continue
        number = NUMBER.match(line)
        if number:
            if not parts and lines and all(_TITLE.fullmatch(s) for s in lines):
                lines, originals = [], []
            if lines:
                parts.append(Fragment("\n".join(lines), "\n".join(originals)))
                lines, originals = [], []
            value = next(n for n in number.groups() if n is not None)
            line = f"{value}. {line[number.end():]}"
        lines.append(line)
        originals.append(original)
    if lines:
        parts.append(Fragment("\n".join(lines), "\n".join(originals)))
    return parts


def _windows(item: Fragment, limit: int, overlap: int) -> list[list[Fragment]]:
    # Map normalized line positions to the original characters in one pass.
    offsets: list[int] = []
    base = 0
    for i, original in enumerate(item.original.split("\n")):
        if i:
            offsets.append(base - 1)
        positions: list[int] = []
        clean: list[str] = []
        for j, c in enumerate(original.translate(_WIDTH).replace("\t", " ")):
            if category(c) in {"Cc", "Cf"}:
                continue
            if c.isspace():
                if not clean or clean[-1] == " ":
                    continue
                c = " "
            positions.append(base + j)
            clean.append(c)
        if clean and clean[-1] == " ":
            clean.pop()
            positions.pop()
        match = NUMBER.match("".join(clean))
        if i == 0 and match:
            prefix = next(n for n in match.groups() if n is not None) + ". "
            positions[:match.end()] = [positions[0]] * len(prefix)
        offsets.extend(positions)
        base += len(original) + 1
    offsets.append(len(item.original))
    windows = []
    for start in range(0, len(item.text), limit - overlap):
        end = min(start + limit, len(item.text))
        source = item.original[offsets[start]:offsets[end]]
        windows.append([Fragment(item.text[start:end], source or item.original[:1])])
        if end == len(item.text):
            break
    return windows


def chunk(fragments: list[Fragment], max_chars: int, overlap: int) -> list[list[Fragment]]:
    """Pack whole questions. Only an oversized question needs overlapping windows."""
    if not 0 <= overlap < max_chars:
        raise ValueError("切块长度必须大于重叠长度")
    chunks: list[list[Fragment]] = []
    current: list[Fragment] = []
    length = 0
    for item in fragments:
        if current and length + 1 + len(item.text) > max_chars:
            chunks.append(current)
            current, length = [], 0
        if len(item.text) > max_chars:
            chunks.extend(_windows(item, max_chars, overlap))
            continue
        length += len(item.text) + bool(current)
        current.append(item)
    if current:
        chunks.append(current)
    return chunks
