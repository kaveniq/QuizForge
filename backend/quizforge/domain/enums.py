from enum import Enum


class QuestionType(str, Enum):
    SINGLE = "single"
    MULTIPLE = "multiple"
    JUDGE = "judge"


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
