import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from string import ascii_lowercase, ascii_uppercase
from unicodedata import normalize

from quizforge.domain.answer_format import QuestionAnswer, UserAnswer, store_answer
from quizforge.domain.enums import SUBJECTIVE_TYPES, QuestionType

_HALF_WIDTH = str.maketrans(
    {0x3000: ord(" ")} | {code: code - 0xFEE0 for code in range(0xFF01, 0xFF5F)}
)
_UPPERCASE = str.maketrans(ascii_lowercase, ascii_uppercase)
_SEPARATORS = str.maketrans(";、/|", ",,,,")
_COMMAS = re.compile(r",+")
_SINGLE_ANSWER = re.compile(r"[A-Z]")
_MULTIPLE_ANSWER = re.compile(r"[A-Z](?:,[A-Z])*")
_JUDGE_ALIASES = dict.fromkeys(
    ("TRUE", "T", "对", "正确", "是", "√"), "true"
) | dict.fromkeys(("FALSE", "F", "错", "错误", "否", "×"), "false")


@dataclass(frozen=True)
class JudgeResult:
    is_correct: bool | None
    normalized_user_answer: str
    normalized_correct_answer: str
    answer_missing: bool
    blank_results: list[bool] | None = None


# Handlers receive the normalized standard answer and normalized submission, in that order.
JudgeHandler = Callable[[str, str], bool | list[bool] | None]


def normalize_answer(raw: str, question_type: QuestionType) -> str:
    """Normalize an answer in the order defined by the question schema."""
    if question_type in SUBJECTIVE_TYPES:
        return raw.strip()
    if question_type is QuestionType.FILL_BLANK:
        return raw
    answer = raw.strip().translate(_HALF_WIDTH)
    answer = "".join(answer.split())
    answer = answer.translate(_UPPERCASE)
    if question_type == QuestionType.JUDGE:
        return _JUDGE_ALIASES.get(answer, answer)

    answer = answer.translate(_SEPARATORS)
    answer = _COMMAS.sub(",", answer).strip(",")
    return ",".join(sorted(set(answer.split(","))))


def _judge_single(correct_answer: str, user_answer: str) -> bool:
    return correct_answer == user_answer and _SINGLE_ANSWER.fullmatch(correct_answer) is not None


def _judge_multiple(correct_answer: str, user_answer: str) -> bool:
    expected = set(correct_answer.split(","))
    selected = set(user_answer.split(","))
    return expected == selected and _MULTIPLE_ANSWER.fullmatch(correct_answer) is not None


def _judge_judge(correct_answer: str, user_answer: str) -> bool:
    return correct_answer == user_answer and correct_answer in _JUDGE_ALIASES.values()


def _normalize_blank(value: str) -> str:
    return normalize("NFKC", value).strip().casefold()


def _judge_fill_blank(correct_answer: str, user_answer: str) -> list[bool]:
    expected: list[list[str]] = json.loads(correct_answer)
    submitted: list[str] = json.loads(user_answer)
    return [
        _normalize_blank(answer) in {_normalize_blank(alias) for alias in alternatives}
        for answer, alternatives in zip(submitted, expected, strict=True)
    ]


def _judge_subjective(correct_answer: str, user_answer: str) -> None:
    # Subjective verdicts require the service layer to obtain AI or user input.
    return None


JUDGE_HANDLERS: dict[QuestionType, JudgeHandler] = {
    QuestionType.SINGLE: _judge_single,
    QuestionType.MULTIPLE: _judge_multiple,
    QuestionType.JUDGE: _judge_judge,
    QuestionType.FILL_BLANK: _judge_fill_blank,
    **dict.fromkeys(SUBJECTIVE_TYPES, _judge_subjective),
}


def register_judge_handler(question_type: QuestionType, handler: JudgeHandler) -> None:
    """Register or replace the handler for a question type."""
    JUDGE_HANDLERS[question_type] = handler


def judge_answer(
    question_type: QuestionType, correct_answer: QuestionAnswer, user_answer: UserAnswer,
) -> JudgeResult:
    normalized_correct = normalize_answer(store_answer(correct_answer), question_type)
    normalized_user = normalize_answer(store_answer(user_answer), question_type)
    answer_missing = normalized_correct == ""
    verdict: bool | list[bool] | None = False
    if not answer_missing and (normalized_user or question_type in SUBJECTIVE_TYPES):
        verdict = JUDGE_HANDLERS[question_type](normalized_correct, normalized_user)
    blank_results = verdict if isinstance(verdict, list) else None

    return JudgeResult(
        is_correct=all(verdict) if isinstance(verdict, list) else verdict,
        normalized_user_answer=normalized_user,
        normalized_correct_answer=normalized_correct,
        answer_missing=answer_missing,
        blank_results=blank_results,
    )
