from datetime import UTC, datetime
from typing import Annotated, Generic, Literal, TypeVar

from pydantic import (
    BaseModel, BeforeValidator, ConfigDict, Field, JsonValue, PlainSerializer, RootModel,
    SerializationInfo, SerializerFunctionWrapHandler, StrictBool, field_validator, model_serializer,
    model_validator,
)

from quizforge.domain.answer_format import QuestionAnswer, UserAnswer, normalize_answer_shape
from quizforge.domain.enums import (
    SUBJECTIVE_TYPES, DocumentStatus, ExtractionFailureStatus, JudgeMode, JudgeStatus, QuestionType,
    ReviewStatus,
)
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


class CleaningSummary(BaseModel):
    removed_control_chars: int = 0
    stripped_header_footer_lines: int = 0
    stripped_page_number_lines: int = 0
    stitched_lines: int = 0
    detached_answers_merged: int = 0
    detached_answers_unmatched: int = 0


class DocumentCanonicalTextResponse(BaseModel):
    document_id: int
    filename: str
    has_canonical_text: bool
    canonical_text: str | None = None
    cleaned_at: UTCDateTime | None = None
    cleaning_summary: CleaningSummary | None = None


class DocumentSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    filename: str
    status: DocumentStatus
    question_count: int
    failed_count: int
    skipped_duplicate_count: int = 0
    has_canonical_text: bool = False
    created_at: UTCDateTime


class DocumentResponse(DocumentSummary):
    bank_id: int


ExtractionSource = Literal["rule", "llm", "manual"]


class ImportAccepted(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    job_id: str
    document_id: int
    status: Literal["queued"]


class ImportJobSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    job_id: str
    document_id: int
    status: Literal["queued", "running", "success", "partial", "failed"]
    stage: str
    total_chunks: int
    completed_chunks: int
    rule_extracted_count: int
    llm_extracted_count: int
    created_questions_count: int
    failed_items_count: int
    skipped_duplicate_count: int = 0
    has_canonical_text: bool = False
    error_message: str | None


class DocumentRecoverySummary(DocumentResponse):
    latest_import_job: ImportJobSummary | None = None
    pending_count: int
    recovered_count: int
    unavailable_count: int


class FailureDocumentSummary(DocumentRecoverySummary):
    retryable_count: int


class RecognizedQuestion(BaseModel):
    question_no: JsonValue = None
    type: JsonValue = None
    stem: JsonValue = None
    options: JsonValue = None
    answer: JsonValue = None
    analysis: JsonValue = None
    key_points: JsonValue = None


class ExtractionFailureDetail(ExtractionFailure):
    id: int
    source_excerpt: str | None
    recognized: RecognizedQuestion
    status: ExtractionFailureStatus
    recovered_question_id: int | None


class ExtractionFailurePage(Page[ExtractionFailureDetail]):
    document: FailureDocumentSummary


RetryStatus = Literal["succeeded", "failed", "skipped_no_excerpt", "skipped_resolved"]


class ExtractionRetryItem(BaseModel):
    failure_id: int
    status: RetryStatus
    question_ids: list[int] = Field(default_factory=list)
    reason: str | None = None


class ExtractionRetryResponse(BaseModel):
    total: int
    processed: int
    succeeded: int
    created_questions: int
    failed: int
    skipped_no_excerpt: int
    skipped_resolved: int
    items: list[ExtractionRetryItem]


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


_AnswerInput = Annotated[QuestionAnswer, BeforeValidator(normalize_answer_shape)]


def _empty_if_null(value: object) -> object:
    return [] if value is None else value


_OptionsInput = Annotated[list[Option], BeforeValidator(_empty_if_null)]


class QuestionCandidate(BaseModel):
    type: QuestionType
    stem: str
    options: _OptionsInput = Field(default_factory=list)
    answer: _AnswerInput
    analysis: str
    question_no: str = ""
    key_points: list[str] | None = None


class QuestionResponse(QuestionPreview):
    document_id: int
    bank_id: int
    options: list[Option]
    answer: QuestionAnswer
    analysis: str
    key_points: list[str] | None = None
    review_status: ReviewStatus
    source_excerpt: str
    source_filename: str
    created_at: UTCDateTime
    updated_at: UTCDateTime

    @model_serializer(mode="wrap")
    def serialize_question(
        self, handler: SerializerFunctionWrapHandler, info: SerializationInfo,
    ) -> object:
        result = handler(self)
        if info.mode == "json" and self.type not in SUBJECTIVE_TYPES:
            result.pop("key_points", None)
        return result


class QuestionAsset(QuestionResponse):
    extraction_source: ExtractionSource | None
    content_hash: str | None
    import_job_id: str | None


class AssetPage(BaseModel):
    items: list[QuestionAsset]
    total: int
    offset: int
    limit: int


class QuestionRecoverySubmission(RootModel[object]):
    """Defer field validation until after checking for an existing recovery."""


class QuestionRecoveryInput(BaseModel):
    # Keep unrecognized type strings for the same V1 error as a question edit.
    type: str
    stem: str
    options: _OptionsInput = Field(default_factory=list)
    answer: _AnswerInput
    analysis: str
    key_points: list[str] | None = None


class QuestionRecoveryResponse(BaseModel):
    failure: ExtractionFailureDetail
    question: QuestionResponse


class QuestionPatch(BaseModel):
    model_config = ConfigDict(extra="ignore")

    type: str | None = None
    stem: str | None = None
    options: list[Option] | None = None
    answer: _AnswerInput | None = None
    analysis: str | None = None
    key_points: list[str] | None = None

    @field_validator("options", mode="before")
    @classmethod
    def normalize_options(cls, value: object) -> object:
        return _empty_if_null(value)

    @field_validator("type", "stem", "answer", "analysis", mode="before")
    @classmethod
    def reject_null(cls, value: object) -> object:
        if value is None:
            raise ValueError("题目字段不能为 null")
        return value


class AnswerRequest(BaseModel):
    question_id: int
    user_answer: UserAnswer


class AnswerResponse(BaseModel):
    record_id: int
    question_id: int
    user_answer: UserAnswer
    correct_answer: QuestionAnswer
    is_correct: bool | None
    analysis: str
    answer_missing: bool


class ExtendedAnswerResponse(AnswerResponse):
    judge_mode: JudgeMode
    judge_status: JudgeStatus
    judge_feedback: str | None = None
    blank_results: list[bool] | None = None
    key_points: list[str] | None = None
    matched_key_points: list[str] | None = None
    original_is_correct: bool | None = None


class SelfEvalRequest(BaseModel):
    is_correct: StrictBool


class OverrideRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    is_correct: StrictBool | None = None
    revert: StrictBool | None = None

    @model_validator(mode="after")
    def require_one_operation(self) -> "OverrideRequest":
        valid_override = self.model_fields_set == {"is_correct"} and self.is_correct is not None
        valid_revert = self.model_fields_set == {"revert"} and self.revert is True
        if not (valid_override or valid_revert):
            raise ValueError("请选择设置正误或撤销改判")
        return self


class WrongRecord(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    question_id: int
    order_index: int
    question_no: str
    type: QuestionType
    stem: str
    user_answer: UserAnswer
    correct_answer: QuestionAnswer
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
