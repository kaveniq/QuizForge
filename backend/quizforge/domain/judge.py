import re
from collections.abc import Callable
from dataclasses import dataclass
from string import ascii_lowercase, ascii_uppercase

from quizforge.domain.enums import QuestionType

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
    is_correct: bool
    normalized_user_answer: str
    normalized_correct_answer: str
    answer_missing: bool


# Handlers receive the normalized standard answer and normalized submission, in that order.
JudgeHandler = Callable[[str, str], bool]


def normalize_answer(raw: str, question_type: QuestionType) -> str:
    """Normalize an answer in the order defined by the question schema."""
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


JUDGE_HANDLERS: dict[QuestionType, JudgeHandler] = {
    QuestionType.SINGLE: _judge_single,
    QuestionType.MULTIPLE: _judge_multiple,
    QuestionType.JUDGE: _judge_judge,
}


def register_judge_handler(question_type: QuestionType, handler: JudgeHandler) -> None:
    """Register or replace the handler for a question type."""
    JUDGE_HANDLERS[question_type] = handler


def judge_answer(
    question_type: QuestionType, correct_answer: str, user_answer: str
) -> JudgeResult:
    normalized_correct = normalize_answer(correct_answer, question_type)
    normalized_user = normalize_answer(user_answer, question_type)
    answer_missing = normalized_correct == ""
    is_correct = False
    if not answer_missing and normalized_user:
        is_correct = JUDGE_HANDLERS[question_type](normalized_correct, normalized_user)

    return JudgeResult(
        is_correct=is_correct,
        normalized_user_answer=normalized_user,
        normalized_correct_answer=normalized_correct,
        answer_missing=answer_missing,
    )
