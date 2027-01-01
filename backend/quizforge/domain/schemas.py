from datetime import UTC, datetime
from typing import Annotated, Generic, Literal, TypeVar

from pydantic import BaseModel, ConfigDict, Field, JsonValue, PlainSerializer, RootModel, field_validator

from quizforge.domain.enums import DocumentStatus, ExtractionFailureStatus, QuestionType, ReviewStatus
from quizforge.errors import ErrorCode

T = TypeVar("T")


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


UTCDateTime = Annotated[datetime, PlainSerializer(_as_utc, when_used="json")]


class ErrorInfo(BaseModel):
    code: ErrorCode
    message: str
    detail: object = None


class ErrorResponse(BaseModel):
    error: ErrorInfo


class PaginationParams(BaseModel):
    skip: int = Field(default=0, ge=0)
    limit: int = Field(default=20, ge=1, le=100)


class Page(PaginationParams, Generic[T]):
    items: list[T]
    total: int = Field(ge=0)


class HealthResponse(BaseModel):
    status: Literal["ok"] = "ok"
    version: str
    db: Literal["ok"] = "ok"


class BankName(BaseModel):
    name: Annotated[str, Field(min_length=1, max_length=50)]

    @field_validator("name", mode="before")
    @classmethod
    def strip_name(cls, value: object) -> object:
        return value.strip() if isinstance(value, str) else value


class BankResponse(BankName):
    model_config = ConfigDict(from_attributes=True)

    id: int
    document_count: int
    question_count: int
    created_at: UTCDateTime
    updated_at: UTCDateTime


class BankDeleteResponse(BaseModel):
    deleted: bool
    deleted_documents: int
    deleted_questions: int
    deleted_records: int
    deleted_issues: int


class ExtractionFailure(BaseModel):
    reason: str
    excerpt: str


class DocumentSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    filename: str
    status: DocumentStatus
    question_count: int
    failed_count: int
    created_at: UTCDateTime


class DocumentResponse(DocumentSummary):
    bank_id: int


class DocumentRecoverySummary(DocumentResponse):
    pending_count: int
    recovered_count: int
    unavailable_count: int


class RecognizedQuestion(BaseModel):
    question_no: JsonValue = None
    type: JsonValue = None
    stem: JsonValue = None
    options: JsonValue = None
    answer: JsonValue = None
    analysis: JsonValue = None


class ExtractionFailureDetail(ExtractionFailure):
    id: int
    source_excerpt: str | None
    recognized: RecognizedQuestion
    status: ExtractionFailureStatus
    recovered_question_id: int | None


class ExtractionFailurePage(Page[ExtractionFailureDetail]):
    document: DocumentRecoverySummary


class QuestionPreview(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    order_index: int
    question_no: str
    type: QuestionType
    stem: str


class DocumentImportResponse(BaseModel):
    document: DocumentResponse
    preview: list[QuestionPreview] = Field(max_length=10)
    report: list[ExtractionFailure]


class DocumentDeleteResponse(BaseModel):
    deleted: bool
    deleted_questions: int


class Option(BaseModel):
    key: str
    text: str


class QuestionCandidate(BaseModel):
    type: QuestionType
    stem: str
    options: list[Option] = Field(default_factory=list)
    answer: str
    analysis: str
    question_no: str = ""


class QuestionResponse(QuestionPreview):
    document_id: int
    bank_id: int
    options: list[Option]
    answer: str
    analysis: str
    review_status: ReviewStatus
    source_excerpt: str
    source_filename: str
    created_at: UTCDateTime
    updated_at: UTCDateTime


class QuestionRecoverySubmission(RootModel[object]):
    """Defer field validation until after checking for an existing recovery."""


class QuestionRecoveryInput(BaseModel):
    # Keep unrecognized type strings for the same V1 error as a question edit.
    type: str
    stem: str
    options: list[Option] = Field(default_factory=list)
    answer: str
    analysis: str


class QuestionRecoveryResponse(BaseModel):
    failure: ExtractionFailureDetail
    question: QuestionResponse


class QuestionPatch(BaseModel):
    model_config = ConfigDict(extra="ignore")

    type: str | None = None
    stem: str | None = None
    options: list[Option] | None = None
    answer: str | None = None
    analysis: str | None = None

    @field_validator("type", "stem", "options", "answer", "analysis", mode="before")
    @classmethod
    def reject_null(cls, value: object) -> object:
        if value is None:
            raise ValueError("题目字段不能为 null")
        return value


class AnswerRequest(BaseModel):
    question_id: int
    user_answer: str


class AnswerResponse(BaseModel):
    record_id: int
    question_id: int
    user_answer: str
    correct_answer: str
    is_correct: bool
    analysis: str
    answer_missing: bool


class WrongRecord(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    question_id: int
    order_index: int
    question_no: str
    type: QuestionType
    stem: str
    user_answer: str
    correct_answer: str
    answered_at: UTCDateTime


class IssueFlagRequest(BaseModel):
    question_id: int
    note: str = Field(default="", max_length=200)


class IssueFlagResponse(IssueFlagRequest):
    model_config = ConfigDict(from_attributes=True)

    id: int
    created_at: UTCDateTime


class IssueFlagListItem(IssueFlagResponse):
    bank_id: int
    bank_name: str
    stem_excerpt: str


class IssueFlagDeleteResponse(BaseModel):
    deleted: bool
