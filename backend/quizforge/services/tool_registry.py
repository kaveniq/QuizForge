"""Unified tool registry exporting both OpenAI Function Calling and MCP Tool schemas."""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeoutError
from dataclasses import dataclass, replace
from time import perf_counter
from typing import Generic, TypeVar, cast
from uuid import uuid4

from openai.types.chat import ChatCompletionMessageParam, ChatCompletionToolParam
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy.orm import Session, sessionmaker

from quizforge.config import Settings
from quizforge.domain.answer_format import count_blanks, read_answer, read_submission, store_answer
from quizforge.domain.enums import SUBJECTIVE_TYPES, JudgeMode, JudgeStatus, QuestionType
from quizforge.domain.judge import judge_answer
from quizforge.domain.mastery import derive_knowledge_point, normalize_knowledge_point
from quizforge.domain.schemas import ExtendedAnswerResponse
from quizforge.domain.tutor_schemas import (
    GenerateVariantQuestionsInput,
    GenerateVariantQuestionsOutput,
    GetStudyMemoryInput,
    GetStudyMemoryOutput,
    GetWrongQuestionStatsInput,
    GetWrongQuestionStatsOutput,
    GradeAndRecordAnswerInput,
    GradeAndRecordAnswerOutput,
    GroundedQuestionItem,
    KnowledgePointWrongStat,
    MatchedBankSummary,
    MCPToolDescriptor,
    SearchQuestionsInput,
    SearchQuestionsOutput,
    StudyMemoryResponse,
    UpdateStudyMemoryInput,
    VariantQuestion,
)
from quizforge.domain.validators import validate_question
from quizforge.errors import ErrorCode, QuizForgeError
from quizforge.ingestion.llm_client import ChatLLMClient, OpenAICompatibleClient
from quizforge.persistence.repositories import (
    AnswerRecordRepository,
    BankRepository,
    QuestionRepository,
    StudyMemoryRepository,
)
from quizforge.services.quiz_service import QuizService, SubjectiveJudge
from quizforge.services.study_memory_service import StudyMemoryService

logger = logging.getLogger(__name__)

InputModelT = TypeVar("InputModelT", bound=BaseModel)
OutputModelT = TypeVar("OutputModelT", bound=BaseModel)

_VARIANT_TOOL_NAME = "submit_variant_questions"
_VARIANT_SYSTEM_PROMPT = (
    "你是严谨的考试出题助教。根据目标知识点和参考原题，生成高质量、考点一致但表述或场景有变化的变式题。"
    "必须仅通过指定工具返回严格符合结构要求的变式题："
    "单选题 answer 为单个大写字母；多选题 answer 为升序逗号分隔大写字母；判断题 options 为空且 answer 为 true/false；"
    "填空题题干使用 ____ 表示每个空位，answer 为与空位等长的二维同义答案数组且 options 为空；"
    "名词解释与简答题 options 为空且 answer 非空。题干不得以选项编号开头。"
)


@dataclass(frozen=True)
class ToolContext:
    session: Session
    settings: Settings
    user_id: str
    llm_client: ChatLLMClient | None = None
    session_factory: sessionmaker[Session] | None = None
    timeout_seconds: float | None = None


class ToolExecutionResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    ok: bool
    data: dict[str, object] | None = None
    error_code: str | None = None
    error_message: str | None = None
    duration_ms: float = 0.0


@dataclass(frozen=True)
class ToolDefinition(Generic[InputModelT, OutputModelT]):
    name: str
    description: str
    input_model: type[InputModelT]
    handler: Callable[[InputModelT, ToolContext], OutputModelT]

    def json_schema(self) -> dict[str, object]:
        schema = self.input_model.model_json_schema()
        schema.setdefault("type", "object")
        schema.setdefault("properties", {})
        return schema

    def to_openai_tool(self) -> ChatCompletionToolParam:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.json_schema(),
            },
        }

    def to_mcp_tool(self) -> MCPToolDescriptor:
        return MCPToolDescriptor(
            name=self.name,
            description=self.description,
            inputSchema=self.json_schema(),
        )


class ToolRegistry:
    """Single source of truth for QuizForge tutor tools across OpenAI and MCP."""

    def __init__(self) -> None:
        self._tools: dict[str, ToolDefinition[BaseModel, BaseModel]] = {}

    def register(self, definition: ToolDefinition[InputModelT, OutputModelT]) -> None:
        self._tools[definition.name] = cast(ToolDefinition[BaseModel, BaseModel], definition)

    def has_tool(self, name: str) -> bool:
        return name in self._tools

    def list_names(self) -> list[str]:
        return list(self._tools.keys())

    def to_openai_tools(self) -> list[ChatCompletionToolParam]:
        return [definition.to_openai_tool() for definition in self._tools.values()]

    def to_mcp_tools(self) -> list[MCPToolDescriptor]:
        return [definition.to_mcp_tool() for definition in self._tools.values()]

    def execute(
        self,
        name: str,
        raw_arguments: dict[str, object] | str | None,
        context: ToolContext,
        *,
        timeout_seconds: float | None = None,
    ) -> ToolExecutionResult:
        started_at = perf_counter()
        definition = self._tools.get(name)
        if definition is None:
            return ToolExecutionResult(
                ok=False,
                error_code="UNKNOWN_TOOL",
                error_message=f"未知工具: {name}",
                duration_ms=round((perf_counter() - started_at) * 1000, 2),
            )

        parsed_args: dict[str, object]
        if raw_arguments is None:
            parsed_args = {}
        elif isinstance(raw_arguments, str):
            text = raw_arguments.strip()
            if not text:
                parsed_args = {}
            else:
                try:
                    loaded = json.loads(text)
                except json.JSONDecodeError:
                    return ToolExecutionResult(
                        ok=False,
                        error_code="INVALID_TOOL_ARGUMENTS",
                        error_message="工具参数不是合法的 JSON 对象",
                        duration_ms=round((perf_counter() - started_at) * 1000, 2),
                    )
                if not isinstance(loaded, dict):
                    return ToolExecutionResult(
                        ok=False,
                        error_code="INVALID_TOOL_ARGUMENTS",
                        error_message="工具参数必须是 JSON 对象",
                        duration_ms=round((perf_counter() - started_at) * 1000, 2),
                    )
                parsed_args = loaded
        elif isinstance(raw_arguments, dict):
            parsed_args = raw_arguments
        else:
            return ToolExecutionResult(
                ok=False,
                error_code="INVALID_TOOL_ARGUMENTS",
                error_message="工具参数必须是对象",
                duration_ms=round((perf_counter() - started_at) * 1000, 2),
            )

        try:
            validated_input = definition.input_model.model_validate(parsed_args)
        except ValidationError as error:
            details = "; ".join(
                f"{'.'.join(str(part) for part in item['loc'])}: {item['msg']}"
                for item in error.errors()
            )
            return ToolExecutionResult(
                ok=False,
                error_code="INVALID_TOOL_ARGUMENTS",
                error_message=f"参数校验失败: {details}",
                duration_ms=round((perf_counter() - started_at) * 1000, 2),
            )

        effective_timeout = (
            context.settings.tutor_tool_timeout_seconds
            if timeout_seconds is None
            else timeout_seconds
        )
        run_context = replace(context, timeout_seconds=effective_timeout)
        try:
            output = self._run_with_timeout(definition, validated_input, run_context, effective_timeout)
            return ToolExecutionResult(
                ok=True,
                data=output.model_dump(mode="json"),
                duration_ms=round((perf_counter() - started_at) * 1000, 2),
            )
        except FutureTimeoutError:
            logger.warning(
                "工具执行超时",
                extra={"fields": {"tool": name, "timeout_seconds": effective_timeout}},
            )
            return ToolExecutionResult(
                ok=False,
                error_code="TOOL_TIMEOUT",
                error_message=f"工具 {name} 执行超时（>{effective_timeout}s）",
                duration_ms=round((perf_counter() - started_at) * 1000, 2),
            )
        except TimeoutError:
            logger.warning(
                "工具执行超时",
                extra={"fields": {"tool": name, "timeout_seconds": effective_timeout}},
            )
            return ToolExecutionResult(
                ok=False,
                error_code="TOOL_TIMEOUT",
                error_message=f"工具 {name} 执行超时（>{effective_timeout}s）",
                duration_ms=round((perf_counter() - started_at) * 1000, 2),
            )
        except QuizForgeError as error:
            logger.warning(
                "工具业务异常",
                extra={"fields": {"tool": name, "code": error.code.value}},
            )
            return ToolExecutionResult(
                ok=False,
                error_code=error.code.value,
                error_message=error.message,
                duration_ms=round((perf_counter() - started_at) * 1000, 2),
            )
        except Exception as error:
            logger.error(
                "工具执行发生意外错误",
                extra={"fields": {"tool": name, "exception": type(error).__name__}},
            )
            return ToolExecutionResult(
                ok=False,
                error_code=ErrorCode.INTERNAL_ERROR.value,
                error_message="工具执行失败，请稍后重试",
                duration_ms=round((perf_counter() - started_at) * 1000, 2),
            )

    def _run_with_timeout(
        self,
        definition: ToolDefinition[BaseModel, BaseModel],
        validated_input: BaseModel,
        context: ToolContext,
        timeout_seconds: float,
    ) -> BaseModel:
        if context.session_factory is not None and not _is_memory_sqlite(context.session):
            factory = context.session_factory

            def _worker() -> BaseModel:
                with factory() as worker_session:
                    worker_context = replace(context, session=worker_session)
                    return definition.handler(validated_input, worker_context)

            executor = ThreadPoolExecutor(max_workers=1)
            future = executor.submit(_worker)
            try:
                result = future.result(timeout=timeout_seconds)
            except FutureTimeoutError:
                executor.shutdown(wait=False, cancel_futures=True)
                raise
            else:
                executor.shutdown(wait=True)
                context.session.expire_all()
                return result

        started = perf_counter()
        result = definition.handler(validated_input, context)
        if perf_counter() - started > timeout_seconds:
            raise TimeoutError(f"Tool {definition.name} exceeded {timeout_seconds}s")
        return result


def _is_memory_sqlite(session: Session) -> bool:
    bind = session.get_bind()
    url = getattr(bind, "url", None)
    if url is None:
        return True
    database = getattr(url, "database", None)
    query = getattr(url, "query", {})
    return database in (None, "", ":memory:") or query.get("mode") == "memory"


def _resolve_bank_ids(
    session: Session, bank_id: int | None, subject_name: str | None
) -> list[int] | None:
    banks = BankRepository(session)
    if bank_id is not None:
        if banks.get(bank_id) is None:
            raise QuizForgeError(ErrorCode.BANK_NOT_FOUND, "题库不存在", detail={"bank_id": bank_id})
        return [bank_id]
    if subject_name:
        matched = banks.find_by_name_fuzzy(subject_name)
        return [bank.id for bank in matched]
    return None


def _get_llm_client(context: ToolContext) -> ChatLLMClient:
    if context.llm_client is not None:
        return context.llm_client
    return OpenAICompatibleClient(context.settings)


# --- Tool 1: get_wrong_question_stats ---


def _handle_get_wrong_question_stats(
    params: GetWrongQuestionStatsInput, context: ToolContext
) -> GetWrongQuestionStatsOutput:
    bank_ids = _resolve_bank_ids(context.session, params.bank_id, params.subject_name)
    records = AnswerRecordRepository(context.session)
    rows = records.question_outcomes_for_stats(bank_ids=bank_ids)

    bank_totals: dict[int, list[object]] = {}
    kp_groups: dict[tuple[int, int, str], dict[str, object]] = {}
    bank_names: dict[int, str] = {}

    if bank_ids is not None:
        bank_repo = BankRepository(context.session)
        for bid in bank_ids:
            bank_obj = bank_repo.get(bid)
            if bank_obj is not None:
                bank_names[bid] = bank_obj.name
                bank_totals[bid] = [0, 0, 0]

    for bank_id, bank_name, document_id, filename, question_id, source_excerpt, is_correct in rows:
        bank_names[bank_id] = bank_name
        counters = bank_totals.setdefault(bank_id, [0, 0, 0])
        counters[0] = cast(int, counters[0]) + 1
        if is_correct is not None:
            counters[1] = cast(int, counters[1]) + 1
        if is_correct is False:
            counters[2] = cast(int, counters[2]) + 1

        kp = derive_knowledge_point(filename, source_excerpt)
        group_key = (bank_id, document_id, kp)
        group = kp_groups.get(group_key)
        if group is None:
            group = {
                "bank_id": bank_id,
                "bank_name": bank_name,
                "document_id": document_id,
                "knowledge_point": kp,
                "total_questions": 0,
                "attempted_questions": 0,
                "wrong_question_count": 0,
                "sample_question_ids": [],
            }
            kp_groups[group_key] = group
        group["total_questions"] = cast(int, group["total_questions"]) + 1
        if is_correct is not None:
            group["attempted_questions"] = cast(int, group["attempted_questions"]) + 1
        if is_correct is False:
            group["wrong_question_count"] = cast(int, group["wrong_question_count"]) + 1
            samples = cast(list[int], group["sample_question_ids"])
            if len(samples) < 5:
                samples.append(question_id)

    matched_banks: list[MatchedBankSummary] = []
    total_wrong_questions = 0
    for bid in sorted(bank_totals.keys()):
        total_q, attempted_q, wrong_q = (
            cast(int, bank_totals[bid][0]),
            cast(int, bank_totals[bid][1]),
            cast(int, bank_totals[bid][2]),
        )
        total_wrong_questions += wrong_q
        wrong_rate = round(wrong_q / attempted_q, 4) if attempted_q > 0 else 0.0
        matched_banks.append(
            MatchedBankSummary(
                bank_id=bid,
                bank_name=bank_names[bid],
                total_questions=total_q,
                attempted_questions=attempted_q,
                wrong_question_count=wrong_q,
                wrong_rate=wrong_rate,
            )
        )

    memory_map = StudyMemoryRepository(context.session).map_by_bank_and_kp(
        context.user_id, list(bank_totals.keys())
    )
    weak_stats: list[KnowledgePointWrongStat] = []
    for group in kp_groups.values():
        bid = cast(int, group["bank_id"])
        kp = cast(str, group["knowledge_point"])
        attempted = cast(int, group["attempted_questions"])
        wrong = cast(int, group["wrong_question_count"])
        wrong_rate = round(wrong / attempted, 4) if attempted > 0 else 0.0
        mem = memory_map.get((bid, kp))
        weak_stats.append(
            KnowledgePointWrongStat(
                bank_id=bid,
                bank_name=cast(str, group["bank_name"]),
                document_id=cast(int, group["document_id"]),
                knowledge_point=kp,
                total_questions=cast(int, group["total_questions"]),
                attempted_questions=attempted,
                wrong_question_count=wrong,
                wrong_rate=wrong_rate,
                mastery_score=None if mem is None else mem.mastery_score,
                mastery_level=None if mem is None else mem.mastery_level,
                sample_question_ids=cast(list[int], group["sample_question_ids"]),
            )
        )

    weak_stats.sort(
        key=lambda item: (
            -item.wrong_question_count,
            -item.wrong_rate,
            item.mastery_score if item.mastery_score is not None else 1.0,
            -item.total_questions,
            item.document_id,
        )
    )
    return GetWrongQuestionStatsOutput(
        matched_banks=matched_banks,
        total_wrong_questions=total_wrong_questions,
        weak_knowledge_points=weak_stats[: params.top_k],
    )


# --- Tool 2: search_questions ---


def _handle_search_questions(
    params: SearchQuestionsInput, context: ToolContext
) -> SearchQuestionsOutput:
    bank_ids = _resolve_bank_ids(context.session, params.bank_id, params.subject_name)
    questions = QuestionRepository(context.session)
    items, total = questions.search_for_tutor(
        bank_ids=bank_ids,
        knowledge_point=params.knowledge_point,
        keyword=params.keyword,
        wrong_only=params.wrong_only,
        question_type=params.question_type,
        limit=params.limit,
    )
    return SearchQuestionsOutput(total=total, items=items)


# --- Tool 3: generate_variant_questions ---


class _RawVariantItem(BaseModel):
    model_config = ConfigDict(extra="ignore")

    variant_id: str | None = None
    type: QuestionType
    stem: str = Field(min_length=1)
    options: list[dict[str, str]] = Field(default_factory=list)
    answer: str | list[list[str]] | list[str]
    analysis: str = ""
    key_points: list[str] | None = None
    source_question_id: int | None = None


class _RawVariantBatch(BaseModel):
    model_config = ConfigDict(extra="ignore")

    variants: list[_RawVariantItem] = Field(min_length=1)


_VARIANT_TOOL: ChatCompletionToolParam = {
    "type": "function",
    "function": {
        "name": _VARIANT_TOOL_NAME,
        "description": "提交针对指定知识点生成的结构化变式题列表。",
        "parameters": {
            "type": "object",
            "additionalProperties": False,
            "required": ["variants"],
            "properties": {
                "variants": {
                    "type": "array",
                    "minItems": 1,
                    "items": {
                        "type": "object",
                        "additionalProperties": False,
                        "required": ["type", "stem", "options", "answer", "analysis"],
                        "properties": {
                            "type": {"type": "string", "enum": [kind.value for kind in QuestionType]},
                            "stem": {"type": "string", "minLength": 1},
                            "options": {
                                "type": "array",
                                "items": {
                                    "type": "object",
                                    "additionalProperties": False,
                                    "required": ["key", "text"],
                                    "properties": {
                                        "key": {"type": "string", "pattern": "^[A-Z]$"},
                                        "text": {"type": "string", "minLength": 1},
                                    },
                                },
                            },
                            "answer": {
                                "anyOf": [
                                    {"type": "string"},
                                    {
                                        "type": "array",
                                        "items": {"type": "array", "items": {"type": "string"}},
                                    },
                                ],
                            },
                            "analysis": {"type": "string"},
                            "key_points": {
                                "type": ["array", "null"],
                                "items": {"type": "string"},
                            },
                            "source_question_id": {"type": ["integer", "null"]},
                        },
                    },
                },
            },
        },
    },
}


def _collect_grounded_sources(
    params: GenerateVariantQuestionsInput, context: ToolContext, effective_count: int
) -> list[GroundedQuestionItem]:
    question_repo = QuestionRepository(context.session)
    grounded: list[GroundedQuestionItem] = []
    seen_ids: set[int] = set()

    for qid in params.source_question_ids:
        if qid in seen_ids:
            continue
        detail = question_repo.get_detail(qid)
        if detail is not None:
            seen_ids.add(qid)
            grounded.append(
                GroundedQuestionItem(
                    question_id=detail.id,
                    bank_id=detail.bank_id,
                    document_id=detail.document_id,
                    knowledge_point=derive_knowledge_point(detail.source_filename, detail.source_excerpt),
                    question_no=detail.question_no,
                    type=detail.type,
                    stem=detail.stem,
                    options=detail.options,
                    answer=detail.answer,
                    analysis=detail.analysis,
                    key_points=detail.key_points,
                    source_filename=detail.source_filename,
                    is_latest_wrong=False,
                )
            )

    if not grounded and params.bank_id is not None:
        auto_items, _ = question_repo.search_for_tutor(
            bank_ids=[params.bank_id],
            knowledge_point=params.knowledge_point,
            limit=min(max(effective_count * 2, 3), 6),
        )
        if not auto_items:
            auto_items, _ = question_repo.search_for_tutor(
                bank_ids=[params.bank_id],
                limit=min(max(effective_count * 2, 3), 6),
            )
        grounded.extend(auto_items)

    return grounded


def _parse_variant_batch(
    raw_payload: str, knowledge_point: str, effective_count: int, valid_source_ids: set[int]
) -> tuple[list[VariantQuestion], list[str]]:
    errors: list[str] = []
    try:
        batch = _RawVariantBatch.model_validate_json(raw_payload)
    except ValidationError as error:
        return [], [f"结构校验失败: {error.errors()[0]['msg']}"]

    variants: list[VariantQuestion] = []
    for index, item in enumerate(batch.variants[:effective_count], start=1):
        try:
            candidate = VariantQuestion.model_validate(
                {
                    "variant_id": (item.variant_id or "").strip() or f"var_{uuid4().hex[:8]}",
                    "type": item.type,
                    "stem": item.stem,
                    "options": item.options,
                    "answer": item.answer,
                    "analysis": item.analysis,
                    "key_points": item.key_points if item.type in SUBJECTIVE_TYPES else None,
                    "knowledge_point": knowledge_point,
                    "source_question_id": (
                        item.source_question_id
                        if item.source_question_id is not None
                        and (not valid_source_ids or item.source_question_id in valid_source_ids)
                        else (next(iter(valid_source_ids)) if len(valid_source_ids) == 1 else None)
                    ),
                }
            )
        except ValidationError as error:
            errors.append(f"第{index}题字段非法: {error.errors()[0]['msg']}")
            continue

        violations = validate_question(
            {
                "type": candidate.type.value,
                "stem": candidate.stem,
                "options": [opt.model_dump() for opt in candidate.options],
                "answer": candidate.answer,
                "analysis": candidate.analysis,
                "key_points": candidate.key_points,
            }
        )
        if violations:
            codes = ",".join(v.code for v in violations)
            errors.append(f"第{index}题未通过规则校验({codes})")
            continue
        if candidate.answer == "":
            errors.append(f"第{index}题缺少标准答案")
            continue
        variants.append(candidate)

    return variants, errors


def _handle_generate_variant_questions(
    params: GenerateVariantQuestionsInput, context: ToolContext
) -> GenerateVariantQuestionsOutput:
    settings = context.settings
    if params.bank_id is not None and BankRepository(context.session).get(params.bank_id) is None:
        raise QuizForgeError(ErrorCode.BANK_NOT_FOUND, "题库不存在", detail={"bank_id": params.bank_id})

    normalized_kp = normalize_knowledge_point(params.knowledge_point)
    requested_count = params.count if params.count is not None else settings.tutor_default_variant_count
    effective_count = min(requested_count, settings.tutor_max_variant_count)
    grounded = _collect_grounded_sources(params, context, effective_count)
    grounded_ids = [item.question_id for item in grounded]

    user_payload = {
        "knowledge_point": normalized_kp,
        "count": effective_count,
        "question_types": [kind.value for kind in params.question_types] if params.question_types else None,
        "difficulty_focus": params.difficulty_focus,
        "reference_questions": [
            {
                "question_id": item.question_id,
                "type": item.type.value,
                "stem": item.stem,
                "options": [opt.model_dump() for opt in item.options],
                "answer": item.answer,
                "analysis": item.analysis,
            }
            for item in grounded
        ],
    }
    messages: list[ChatCompletionMessageParam] = [
        {"role": "system", "content": _VARIANT_SYSTEM_PROMPT},
        {"role": "user", "content": json.dumps(user_payload, ensure_ascii=False)},
    ]

    llm_client = _get_llm_client(context)
    model = settings.tutor_model.strip() or settings.llm_model
    timeout = (
        min(settings.llm_timeout_seconds, context.timeout_seconds)
        if context.timeout_seconds is not None
        else settings.llm_timeout_seconds
    )

    last_errors: list[str] = []
    for attempt in range(settings.tutor_variant_max_retries + 1):
        response = llm_client.chat_with_tools(
            messages=messages,
            tools=[_VARIANT_TOOL],
            model=model,
            temperature=settings.tutor_temperature,
            tool_choice={"type": "function", "function": {"name": _VARIANT_TOOL_NAME}},
            timeout_seconds=timeout,
        )
        raw_payload = ""
        for call in response.tool_calls:
            if call.name == _VARIANT_TOOL_NAME and call.arguments.strip():
                raw_payload = call.arguments
                break
        if not raw_payload and response.content.strip().startswith("{"):
            raw_payload = response.content.strip()

        if not raw_payload:
            last_errors = ["模型未返回有效的变式题结构化载荷"]
        else:
            variants, errors = _parse_variant_batch(
                raw_payload, normalized_kp, effective_count, set(grounded_ids)
            )
            if variants:
                return GenerateVariantQuestionsOutput(
                    knowledge_point=normalized_kp,
                    bank_id=params.bank_id,
                    requested_count=requested_count,
                    applied_limit=effective_count,
                    grounded_source_ids=grounded_ids,
                    variants=variants,
                )
            last_errors = errors or ["未能生成通过校验的变式题"]

        if attempt < settings.tutor_variant_max_retries:
            messages.append(
                {
                    "role": "user",
                    "content": "上次生成的变式题校验失败，请修正后重新调用工具：\n"
                    + "；".join(last_errors),
                }
            )

    raise QuizForgeError(
        ErrorCode.EXTRACTION_FAILED,
        "变式题生成未通过结构校验：" + "；".join(last_errors),
    )


# --- Tool 4: grade_and_record_answer ---


def _handle_grade_and_record_answer(
    params: GradeAndRecordAnswerInput, context: ToolContext
) -> GradeAndRecordAnswerOutput:
    memory_service = StudyMemoryService(context.session, context.settings)
    llm_client = _get_llm_client(context)
    subjective_judge = cast(SubjectiveJudge, llm_client) if hasattr(llm_client, "grade_subjective") else None

    if params.question_id is not None:
        question_repo = QuestionRepository(context.session)
        detail = question_repo.get_detail(params.question_id)
        if detail is None:
            raise QuizForgeError(
                ErrorCode.QUESTION_NOT_FOUND, "题目不存在", detail={"question_id": params.question_id}
            )
        quiz_service = QuizService(
            context.session, settings=context.settings, llm_client=subjective_judge
        )
        answer_result = quiz_service.submit_answer(params.question_id, params.user_answer)
        knowledge_point = normalize_knowledge_point(
            params.knowledge_point or derive_knowledge_point(detail.source_filename, detail.source_excerpt)
        )
        memory: StudyMemoryResponse | None = None
        if answer_result.is_correct is not None:
            memory = memory_service.record_practice_result(
                user_id=context.user_id,
                bank_id=detail.bank_id,
                knowledge_point=knowledge_point,
                is_correct=answer_result.is_correct,
                weakness_note=params.weakness_note,
            )

        if isinstance(answer_result, ExtendedAnswerResponse):
            judge_mode_out = answer_result.judge_mode
            judge_status_out = answer_result.judge_status
            judge_feedback_out = answer_result.judge_feedback
            blank_results_out = answer_result.blank_results
        else:
            judge_mode_out = JudgeMode.RULE
            judge_status_out = JudgeStatus.GRADED
            judge_feedback_out = None
            blank_results_out = None

        return GradeAndRecordAnswerOutput(
            is_variant=False,
            record_id=answer_result.record_id,
            question_id=detail.id,
            bank_id=detail.bank_id,
            knowledge_point=knowledge_point,
            user_answer=answer_result.user_answer,
            correct_answer=answer_result.correct_answer,
            is_correct=answer_result.is_correct,
            judge_mode=judge_mode_out,
            judge_status=judge_status_out,
            judge_feedback=judge_feedback_out,
            blank_results=blank_results_out,
            analysis=answer_result.analysis,
            answer_missing=answer_result.answer_missing,
            memory=memory,
        )

    # Variant question grading reusing the exact judge dispatch table.
    if (
        params.bank_id is None
        or not params.knowledge_point
        or params.question_type is None
        or params.correct_answer is None
    ):
        raise QuizForgeError(
            ErrorCode.INVALID_INPUT,
            "批改变式题必须提供 bank_id、knowledge_point、question_type 和 correct_answer",
        )
    if BankRepository(context.session).get(params.bank_id) is None:
        raise QuizForgeError(ErrorCode.BANK_NOT_FOUND, "题库不存在", detail={"bank_id": params.bank_id})

    if params.question_type == QuestionType.FILL_BLANK:
        expected_blanks = (
            count_blanks(params.stem)
            if params.stem
            else (len(params.correct_answer) if isinstance(params.correct_answer, list) else 0)
        )
        if not isinstance(params.user_answer, list) or (
            expected_blanks > 0 and len(params.user_answer) != expected_blanks
        ):
            raise QuizForgeError(ErrorCode.INVALID_INPUT, "填空题作答须按顺序提供每个空位的答案")
    elif not isinstance(params.user_answer, str):
        raise QuizForgeError(ErrorCode.INVALID_INPUT, "该题型须以字符串作答")

    judged = judge_answer(params.question_type, params.correct_answer, params.user_answer)
    is_correct = judged.is_correct
    judge_mode = JudgeMode.RULE
    judge_status = JudgeStatus.GRADED
    judge_feedback: str | None = None

    if params.question_type in SUBJECTIVE_TYPES and is_correct is None:
        if context.settings.subjective_judge_mode == JudgeMode.AI and subjective_judge is not None:
            try:
                verdict = subjective_judge.grade_subjective(
                    params.stem or "",
                    store_answer(params.correct_answer),
                    judged.normalized_user_answer,
                    params.key_points,
                )
                is_correct = verdict.is_correct
                judge_mode = JudgeMode.AI
                judge_feedback = verdict.feedback
            except Exception as error:
                logger.warning(
                    "变式主观题 AI 判题失败，转为待自评",
                    extra={"fields": {"exception": type(error).__name__}},
                )
                judge_mode = JudgeMode.SELF_EVAL
                judge_status = JudgeStatus.PENDING_SELF_EVAL
        else:
            judge_mode = JudgeMode.SELF_EVAL
            judge_status = JudgeStatus.PENDING_SELF_EVAL

    normalized_kp = normalize_knowledge_point(params.knowledge_point)
    memory = None
    if is_correct is not None:
        memory = memory_service.record_practice_result(
            user_id=context.user_id,
            bank_id=params.bank_id,
            knowledge_point=normalized_kp,
            is_correct=is_correct,
            weakness_note=params.weakness_note,
        )

    return GradeAndRecordAnswerOutput(
        is_variant=True,
        record_id=None,
        question_id=None,
        bank_id=params.bank_id,
        knowledge_point=normalized_kp,
        user_answer=read_submission(params.question_type, judged.normalized_user_answer),
        correct_answer=read_answer(params.question_type, store_answer(params.correct_answer)),
        is_correct=is_correct,
        judge_mode=judge_mode,
        judge_status=judge_status,
        judge_feedback=judge_feedback,
        blank_results=judged.blank_results,
        analysis=params.analysis,
        answer_missing=judged.answer_missing,
        memory=memory,
    )


# --- Tool 5: get_study_memory ---


def _handle_get_study_memory(
    params: GetStudyMemoryInput, context: ToolContext
) -> GetStudyMemoryOutput:
    service = StudyMemoryService(context.session, context.settings)
    page = service.list_memories(
        user_id=context.user_id,
        bank_id=params.bank_id,
        subject_name=params.subject_name,
        knowledge_point=params.knowledge_point,
        mastery_level=params.mastery_level,
        skip=0,
        limit=params.limit,
    )
    return GetStudyMemoryOutput(total=page.total, items=page.items)


# --- Tool 6: update_study_memory ---


def _handle_update_study_memory(
    params: UpdateStudyMemoryInput, context: ToolContext
) -> StudyMemoryResponse:
    service = StudyMemoryService(context.session, context.settings)
    return service.update_weakness_summary(
        user_id=context.user_id,
        bank_id=params.bank_id,
        knowledge_point=params.knowledge_point,
        weakness_summary=params.weakness_summary,
        review_after_hours=params.review_after_hours,
    )


def build_tutor_tool_registry() -> ToolRegistry:
    """Create the default QuizForge unified tool registry with all 6 tutor tools."""
    registry = ToolRegistry()
    registry.register(
        ToolDefinition(
            name="get_wrong_question_stats",
            description="查询指定题库（或按科目名模糊匹配）的错题统计与按章节/知识点聚合的薄弱排行。",
            input_model=GetWrongQuestionStatsInput,
            handler=_handle_get_wrong_question_stats,
        )
    )
    registry.register(
        ToolDefinition(
            name="search_questions",
            description="按题库、章节/知识点、关键词、仅错题开关与题型检索题库原题和解析作为 Grounded 上下文。",
            input_model=SearchQuestionsInput,
            handler=_handle_search_questions,
        )
    )
    registry.register(
        ToolDefinition(
            name="generate_variant_questions",
            description="基于目标知识点与检索到的原题上下文，调用大模型生成严格结构化的针对性变式题。",
            input_model=GenerateVariantQuestionsInput,
            handler=_handle_generate_variant_questions,
        )
    )
    registry.register(
        ToolDefinition(
            name="grade_and_record_answer",
            description="复用判题引擎批改用户的原题或变式题作答，并同步更新对应知识点的学习记忆与掌握度。",
            input_model=GradeAndRecordAnswerInput,
            handler=_handle_grade_and_record_answer,
        )
    )
    registry.register(
        ToolDefinition(
            name="get_study_memory",
            description="读取某题库或特定知识点的学习记忆账本（掌握度、错题次数、薄弱总结、下次复习时间）。",
            input_model=GetStudyMemoryInput,
            handler=_handle_get_study_memory,
        )
    )
    registry.register(
        ToolDefinition(
            name="update_study_memory",
            description="在诊断或辅导后显式补充或更新某知识点的薄弱点备注与复习建议。",
            input_model=UpdateStudyMemoryInput,
            handler=_handle_update_study_memory,
        )
    )
    return registry
