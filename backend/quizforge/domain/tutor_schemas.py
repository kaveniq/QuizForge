"""Pydantic contracts for study memories, unified tutor tools, MCP HTTP, and Tutor Agent API."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, JsonValue, field_validator

from quizforge.domain.answer_format import QuestionAnswer, UserAnswer, normalize_answer_shape
from quizforge.domain.enums import (
    JudgeMode,
    JudgeStatus,
    MasteryLevel,
    QuestionType,
    TutorMessageRole,
)
from quizforge.domain.schemas import Option, UTCDateTime


def _strip_optional(value: object) -> object:
    if isinstance(value, str):
        stripped = value.strip()
        return stripped or None
    return value


def _empty_if_null(value: object) -> object:
    return [] if value is None else value


_AnswerInput = Annotated[QuestionAnswer, BeforeValidator(normalize_answer_shape)]
_OptionsInput = Annotated[list[Option], BeforeValidator(_empty_if_null)]


# --- Study Memory Schemas ---


class StudyMemoryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    user_id: str
    bank_id: int
    knowledge_point: str
    mastery_score: float
    mastery_level: MasteryLevel
    attempt_count: int
    wrong_count: int
    consecutive_correct: int
    weakness_summary: str
    next_review_at: UTCDateTime | None = None
    last_practiced_at: UTCDateTime | None = None
    created_at: UTCDateTime
    updated_at: UTCDateTime


# --- Unified Tool Input / Output Schemas ---


class GetWrongQuestionStatsInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    bank_id: int | None = Field(
        default=None,
        ge=1,
        description="题库 ID，可与 subject_name 二选一；均不传则汇总全部题库",
    )
    subject_name: str | None = Field(
        default=None,
        max_length=100,
        description="科目或题库名称关键词（支持模糊或简称匹配，如 计网 -> 计算机网络）",
    )
    top_k: int = Field(default=10, ge=1, le=50, description="返回最薄弱知识点/章节条数上限")

    @field_validator("subject_name", mode="before")
    @classmethod
    def clean_subject_name(cls, value: object) -> object:
        return _strip_optional(value)


class MatchedBankSummary(BaseModel):
    bank_id: int
    bank_name: str
    total_questions: int
    attempted_questions: int
    wrong_question_count: int
    wrong_rate: float


class KnowledgePointWrongStat(BaseModel):
    bank_id: int
    bank_name: str
    document_id: int
    knowledge_point: str
    total_questions: int
    attempted_questions: int
    wrong_question_count: int
    wrong_rate: float
    mastery_score: float | None = None
    mastery_level: MasteryLevel | None = None
    sample_question_ids: list[int] = Field(default_factory=list)


class GetWrongQuestionStatsOutput(BaseModel):
    matched_banks: list[MatchedBankSummary]
    total_wrong_questions: int
    weak_knowledge_points: list[KnowledgePointWrongStat]


class SearchQuestionsInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    bank_id: int | None = Field(default=None, ge=1, description="题库 ID")
    subject_name: str | None = Field(
        default=None,
        max_length=100,
        description="科目或题库名称模糊匹配（未传 bank_id 时生效）",
    )
    knowledge_point: str | None = Field(
        default=None,
        max_length=120,
        description="章节或知识点名称筛选（匹配来源文件名、原文片段或题干）",
    )
    keyword: str | None = Field(default=None, max_length=120, description="题干或解析关键词")
    wrong_only: bool = Field(default=False, description="是否仅返回最近一次已判作答错误的题目")
    question_type: QuestionType | None = Field(default=None, description="按题型筛选")
    limit: int = Field(default=5, ge=1, le=20, description="最多返回原题条数")

    @field_validator("subject_name", "knowledge_point", "keyword", mode="before")
    @classmethod
    def clean_optional_text(cls, value: object) -> object:
        return _strip_optional(value)


class GroundedQuestionItem(BaseModel):
    question_id: int
    bank_id: int
    document_id: int
    knowledge_point: str
    question_no: str
    type: QuestionType
    stem: str
    options: list[Option] = Field(default_factory=list)
    answer: QuestionAnswer
    analysis: str
    key_points: list[str] | None = None
    source_filename: str
    is_latest_wrong: bool


class SearchQuestionsOutput(BaseModel):
    total: int
    items: list[GroundedQuestionItem]


class VariantQuestion(BaseModel):
    model_config = ConfigDict(extra="forbid")

    variant_id: str = Field(min_length=1, max_length=64)
    type: QuestionType
    stem: str = Field(min_length=1)
    options: _OptionsInput = Field(default_factory=list)
    answer: _AnswerInput
    analysis: str = Field(default="")
    key_points: list[str] | None = None
    knowledge_point: str = Field(min_length=1, max_length=120)
    source_question_id: int | None = None


class GenerateVariantQuestionsInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    knowledge_point: str = Field(min_length=1, max_length=120, description="目标考察知识点或章节")
    bank_id: int | None = Field(default=None, ge=1, description="所属题库 ID")
    source_question_ids: list[int] = Field(
        default_factory=list,
        description="参考原题 ID 列表（建议先调用 search_questions 获取 Grounded 上下文）",
    )
    count: int | None = Field(
        default=None,
        ge=1,
        le=20,
        description="生成变式题数量（受系统配置上限约束）",
    )
    question_types: list[QuestionType] | None = Field(
        default=None,
        description="期望生成的题型列表（可选）",
    )
    difficulty_focus: str = Field(default="", max_length=200, description="薄弱点或出题侧重说明")

    @field_validator("knowledge_point", mode="before")
    @classmethod
    def strip_kp(cls, value: object) -> object:
        return value.strip() if isinstance(value, str) else value


class GenerateVariantQuestionsOutput(BaseModel):
    knowledge_point: str
    bank_id: int | None
    requested_count: int
    applied_limit: int
    grounded_source_ids: list[int]
    variants: list[VariantQuestion]


class GradeAndRecordAnswerInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user_answer: UserAnswer = Field(description="用户作答内容（填空题传字符串数组，其余传字符串）")
    question_id: int | None = Field(default=None, ge=1, description="原题 ID（批改题库原题时传入）")
    bank_id: int | None = Field(default=None, ge=1, description="题库 ID（批改变式题时必填）")
    knowledge_point: str | None = Field(
        default=None,
        max_length=120,
        description="知识点/章节名称（批改变式题时必填；原题缺省时自动推导）",
    )
    question_type: QuestionType | None = Field(
        default=None,
        description="变式题题型（未传 question_id 时必填）",
    )
    stem: str | None = Field(default=None, description="变式题题干（填空/主观题判题上下文）")
    correct_answer: _AnswerInput | None = Field(
        default=None,
        description="变式题标准答案（未传 question_id 时必填）",
    )
    analysis: str = Field(default="", description="变式题解析")
    key_points: list[str] | None = Field(default=None, description="主观变式题可选采分点")
    weakness_note: str | None = Field(default=None, max_length=300, description="可选错因简明备注")

    @field_validator("knowledge_point", "weakness_note", mode="before")
    @classmethod
    def clean_optional_fields(cls, value: object) -> object:
        return _strip_optional(value)


class GradeAndRecordAnswerOutput(BaseModel):
    is_variant: bool
    record_id: int | None = None
    question_id: int | None = None
    bank_id: int
    knowledge_point: str
    user_answer: UserAnswer
    correct_answer: QuestionAnswer
    is_correct: bool | None
    judge_mode: JudgeMode
    judge_status: JudgeStatus
    judge_feedback: str | None = None
    blank_results: list[bool] | None = None
    analysis: str
    answer_missing: bool
    memory: StudyMemoryResponse | None = None


class GetStudyMemoryInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    bank_id: int | None = Field(default=None, ge=1, description="题库 ID")
    subject_name: str | None = Field(
        default=None,
        max_length=100,
        description="科目或题库名称模糊匹配（未传 bank_id 时生效）",
    )
    knowledge_point: str | None = Field(default=None, max_length=120, description="知识点关键词筛选")
    mastery_level: MasteryLevel | None = Field(default=None, description="掌握度等级筛选")
    limit: int = Field(default=20, ge=1, le=100, description="最多返回条数")

    @field_validator("subject_name", "knowledge_point", mode="before")
    @classmethod
    def clean_filters(cls, value: object) -> object:
        return _strip_optional(value)


class GetStudyMemoryOutput(BaseModel):
    total: int
    items: list[StudyMemoryResponse]


class UpdateStudyMemoryInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    bank_id: int = Field(ge=1, description="题库 ID")
    knowledge_point: str = Field(min_length=1, max_length=120, description="知识点/章节名称")
    weakness_summary: str = Field(min_length=1, max_length=500, description="薄弱点诊断与复习建议")
    review_after_hours: int | None = Field(
        default=None,
        ge=1,
        le=720,
        description="可选：自定义距下次复习的小时数",
    )

    @field_validator("knowledge_point", "weakness_summary", mode="before")
    @classmethod
    def strip_required_text(cls, value: object) -> object:
        return value.strip() if isinstance(value, str) else value


# --- MCP Protocol Schemas ---


class MCPToolDescriptor(BaseModel):
    name: str
    description: str
    inputSchema: dict[str, object]


class MCPTextContent(BaseModel):
    type: Literal["text"] = "text"
    text: str


class MCPToolCallResult(BaseModel):
    content: list[MCPTextContent]
    structuredContent: dict[str, object] | None = None
    isError: bool = False


class JSONRPCErrorObject(BaseModel):
    code: int
    message: str
    data: JsonValue | None = None


class JSONRPCResponse(BaseModel):
    jsonrpc: Literal["2.0"] = "2.0"
    id: str | int | None = None
    result: dict[str, object] | None = None
    error: JSONRPCErrorObject | None = None

    def to_wire_dict(self) -> dict[str, object]:
        payload: dict[str, object] = {"jsonrpc": self.jsonrpc, "id": self.id}
        if self.error is not None:
            payload["error"] = self.error.model_dump(mode="json", exclude_none=True)
        else:
            payload["result"] = self.result if self.result is not None else {}
        return payload


# --- Tutor Agent API Schemas ---


class ToolTraceItem(BaseModel):
    step: int = Field(ge=1)
    tool_name: str
    arguments: dict[str, JsonValue] = Field(default_factory=dict)
    success: bool
    duration_ms: float = Field(ge=0.0)
    error: str | None = None
    result_preview: str = ""


class TutorChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    message: str = Field(min_length=1, max_length=4000)
    session_id: str | None = Field(default=None, min_length=1, max_length=36)
    bank_id: int | None = Field(default=None, ge=1)

    @field_validator("message", mode="before")
    @classmethod
    def strip_message(cls, value: object) -> object:
        return value.strip() if isinstance(value, str) else value

    @field_validator("session_id", mode="before")
    @classmethod
    def clean_session_id(cls, value: object) -> object:
        return _strip_optional(value)


class TutorChatResponse(BaseModel):
    session_id: str
    bank_id: int | None
    reply: str
    generated_questions: list[VariantQuestion] = Field(default_factory=list)
    tool_trace: list[ToolTraceItem] = Field(default_factory=list)
    steps_used: int = Field(ge=0)
    stopped_by_max_steps: bool = False


class TutorSessionSummary(BaseModel):
    session_id: str
    user_id: str
    bank_id: int | None
    title: str
    message_count: int = Field(ge=0)
    created_at: UTCDateTime
    updated_at: UTCDateTime


class TutorMessageResponse(BaseModel):
    id: int
    session_id: str
    role: TutorMessageRole
    content: str
    tool_name: str | None = None
    tool_call_id: str | None = None
    generated_questions: list[VariantQuestion] = Field(default_factory=list)
    tool_trace: list[ToolTraceItem] = Field(default_factory=list)
    created_at: UTCDateTime


class TutorSessionDetail(TutorSessionSummary):
    messages: list[TutorMessageResponse] = Field(default_factory=list)


class TutorSessionDeleteResponse(BaseModel):
    deleted: bool
    deleted_messages: int
