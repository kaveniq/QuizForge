import json

from quizforge.domain.enums import QuestionType

BLANK_PLACEHOLDER = "____"
QuestionAnswer = str | list[list[str]]
UserAnswer = str | list[str]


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
