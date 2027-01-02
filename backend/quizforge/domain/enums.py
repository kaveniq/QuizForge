from enum import Enum


class QuestionType(str, Enum):
    SINGLE = "single"
    MULTIPLE = "multiple"
    JUDGE = "judge"
    FILL_BLANK = "fill_blank"
    TERM_DEFINITION = "term_definition"
    SHORT_ANSWER = "short_answer"


SUBJECTIVE_TYPES = frozenset((QuestionType.TERM_DEFINITION, QuestionType.SHORT_ANSWER))


class JudgeMode(str, Enum):
    RULE = "rule"
    AI = "ai"
    SELF_EVAL = "self_eval"
    MANUAL_OVERRIDE = "manual_override"


class JudgeStatus(str, Enum):
    GRADED = "graded"
    PENDING_SELF_EVAL = "pending_self_eval"


class ReviewStatus(str, Enum):
    UNVERIFIED = "unverified"
    CORRECTED = "corrected"


class DocumentStatus(str, Enum):
    PENDING = "pending"
    SUCCESS = "success"
    PARTIAL = "partial"
    FAILED = "failed"


class ExtractionFailureStatus(str, Enum):
    PENDING = "pending"
    RECOVERED = "recovered"


class CanonicalTextFormat(str, Enum):
    MD = "md"
    TXT = "txt"


class MasteryLevel(str, Enum):
    WEAK = "weak"
    DEVELOPING = "developing"
    PROFICIENT = "proficient"
    MASTERED = "mastered"


class TutorMessageRole(str, Enum):
    SYSTEM = "system"
    USER = "user"
    ASSISTANT = "assistant"
    TOOL = "tool"
