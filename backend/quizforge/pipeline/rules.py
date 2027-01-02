import re

from quizforge.domain.answer_format import (
    QuestionAnswer, count_blanks, normalize_blank_placeholders,
)
from quizforge.domain.enums import QuestionType
from quizforge.domain.schemas import Option, QuestionCandidate

from .text import NUMBER

_ANSWER = re.compile(
    r"(?:^|[\s|])(?:【(?:参考|正确|标准)?答案】\s*[:：]?|(?:参考|正确|标准)?答案\s*[:：])\s*",
    re.M,
)
_ANALYSIS = re.compile(
    r"(?:^|[\s|])(?:【(?:答案|参考)?解析】\s*[:：]?|(?:答案|参考)?解析\s*[:：])\s*",
    re.M,
)
_OPTION = re.compile(r"(?:^|[ \n|])([A-Z])[.．、)）]\s*", re.M)
_JUDGE = {
    "正确": "true", "对": "true", "是": "true", "√": "true", "true": "true", "t": "true",
    "错误": "false", "错": "false", "否": "false", "×": "false", "false": "false", "f": "false",
}


def _clean_cell_edges(value: str) -> str:
    return value.strip().strip("|").strip()


def parse_rule(text: str) -> QuestionCandidate | None:
    number = NUMBER.match(text)
    answers = list(_ANSWER.finditer(text))
    if not number or len(answers) != 1:
        return None
    body = _clean_cell_edges(text[number.end():answers[0].start()])
    fields = _ANALYSIS.split(text[answers[0].end():], maxsplit=1)
    raw = _clean_cell_edges(fields[0])
    if not raw or not body:
        return None
    options: list[Option] = []
    answer: QuestionAnswer
    markers = list(_OPTION.finditer(body))
    if markers:
        if not re.fullmatch(r"[A-Z](?:[,，、;/\s]*[A-Z])*", raw):
            return None
        keys = re.findall("[A-Z]", raw)
        kind = QuestionType.SINGLE if len(keys) == 1 else QuestionType.MULTIPLE
        answer = ",".join(sorted(keys))
        for i, marker in enumerate(markers):
            end = markers[i + 1].start() if i + 1 < len(markers) else len(body)
            options.append(Option(key=marker[1], text=_clean_cell_edges(body[marker.end():end])))
        stem = _clean_cell_edges(body[:markers[0].start()])
    elif count_blanks(body) > 0:
        kind = QuestionType.FILL_BLANK
        stem = normalize_blank_placeholders(body)
        blanks = [raw]
        if count_blanks(stem) > 1:
            blanks = re.split(r"[;；]", raw)
            if len(blanks) == 1:
                blanks = re.split(r"[,，、]", raw)
        answer = [[alt.strip() for alt in blank.split("|")] for blank in blanks]
    elif raw.casefold() in _JUDGE:
        kind, stem, answer = QuestionType.JUDGE, body, _JUDGE[raw.casefold()]
    else:
        return None
    return QuestionCandidate(
        type=kind, stem=stem, answer=answer, options=options,
        analysis=_clean_cell_edges(fields[1]) if len(fields) > 1 else "",
        question_no=next(n for n in number.groups() if n is not None),
    )
