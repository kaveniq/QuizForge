import hashlib
import json
import unicodedata
from typing import Literal

from pydantic import ValidationError

from quizforge.domain.answer_format import QuestionAnswer
from quizforge.domain.enums import QuestionType
from quizforge.domain.schemas import QuestionCandidate, RecognizedQuestion
from quizforge.domain.validators import validate_question

from .contracts import CleanedQuestion, FailedExtractionItem


def _canonical(text: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", text).split())


def content_hash(kind: QuestionType, stem: str, answer: QuestionAnswer) -> str:
    normalized = (_canonical(answer) if isinstance(answer, str)
                  else [sorted({_canonical(alt) for alt in blank}) for blank in answer])
    data = json.dumps([kind.value, _canonical(stem), normalized], ensure_ascii=False,
                      separators=(",", ":"))
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


def validate(raw: object, source: Literal["rule", "llm"], original: str) -> CleanedQuestion | FailedExtractionItem:
    if isinstance(raw, (dict, QuestionCandidate)):
        violations = validate_question(raw)
        if violations:
            reason = "；".join(f"{v.code}: {v.message}" for v in violations)
            recognized = RecognizedQuestion.model_validate(raw) if isinstance(raw, dict) else None
            return FailedExtractionItem(reason, original, recognized)
    try:
        candidate = raw if isinstance(raw, QuestionCandidate) else QuestionCandidate.model_validate(raw)
        return CleanedQuestion(candidate, original, source,
                               content_hash(candidate.type, candidate.stem, candidate.answer))
    except ValidationError:
        reason = "题目字段不符合抽取契约"
    recognized = RecognizedQuestion.model_validate(raw) if isinstance(raw, dict) else None
    return FailedExtractionItem(reason, original, recognized)
