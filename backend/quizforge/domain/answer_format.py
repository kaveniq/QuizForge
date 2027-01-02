import json
import re

from quizforge.domain.enums import QuestionType

BLANK_PLACEHOLDER = "____"
BLANK_PATTERN = re.compile(r"_{3,}[^\S\r\n]*\d+[^\S\r\n]*_{3,}|_{3,}")
QuestionAnswer = str | list[list[str]]
UserAnswer = str | list[str]


def count_blanks(stem: str) -> int:
    """Count blank placeholders in a fill-in-the-blank stem."""
    return len(BLANK_PATTERN.findall(stem))


def split_blanks(stem: str) -> list[str]:
    """Split a fill-in-the-blank stem around blank placeholders."""
    return BLANK_PATTERN.split(stem)


def normalize_blank_placeholders(text: str) -> str:
    """Normalize numbered or plain underscore blanks to the canonical placeholder."""
    return BLANK_PATTERN.sub(BLANK_PLACEHOLDER, text)


def normalize_answer_shape(value: object) -> object:
    if isinstance(value, list) and all(isinstance(item, str) for item in value):
        return [[item] for item in value]
    return value


def store_answer(answer: QuestionAnswer | UserAnswer) -> str:
    return answer if isinstance(answer, str) else json.dumps(answer, ensure_ascii=False)


def read_answer(question_type: QuestionType, answer: str) -> QuestionAnswer:
    if question_type is QuestionType.FILL_BLANK:
        blanks: list[list[str]] = json.loads(answer)
        return blanks
    return answer


def read_submission(question_type: QuestionType, answer: str) -> UserAnswer:
    if question_type is QuestionType.FILL_BLANK:
        blanks: list[str] = json.loads(answer)
        return blanks
    return answer
