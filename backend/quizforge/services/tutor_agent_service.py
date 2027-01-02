"""AI Tutor Agent multi-step reasoning engine and persistent session management."""

from __future__ import annotations

import json
import logging
from typing import cast
from uuid import uuid4

from openai.types.chat import (
    ChatCompletionAssistantMessageParam,
    ChatCompletionMessageParam,
    ChatCompletionMessageToolCallParam,
    ChatCompletionToolMessageParam,
)
from pydantic import JsonValue
from sqlalchemy.orm import Session, sessionmaker

from quizforge.config import Settings, load_settings
from quizforge.domain.enums import TutorMessageRole
from quizforge.domain.schemas import Page
from quizforge.domain.tutor_schemas import (
    ToolTraceItem,
    TutorChatRequest,
    TutorChatResponse,
    TutorMessageResponse,
    TutorSessionDeleteResponse,
    TutorSessionDetail,
    TutorSessionSummary,
    VariantQuestion,
)
from quizforge.errors import ErrorCode, QuizForgeError
from quizforge.ingestion.llm_client import ChatLLMClient, LLMToolCall, OpenAICompatibleClient
from quizforge.persistence.database import run_with_sqlite_retry
from quizforge.persistence.models import TutorMessage, TutorSession, utc_now
from quizforge.persistence.repositories import (
    BankRepository,
    TutorMessageRepository,
    TutorSessionRepository,
)
from quizforge.services.tool_registry import ToolContext, ToolRegistry, build_tutor_tool_registry

logger = logging.getLogger(__name__)

_DEFAULT_TUTOR_SYSTEM_PROMPT = (
    "你是 QuizForge 的 AI 备考助教 Agent。你可以自主规划并多步调用工具帮助用户高效复习与突击备考。\n"
    "工作原则：\n"
    "1. 先查数据再下结论：遇到复习/突击需求时，优先调用 get_wrong_question_stats 与 get_study_memory 定位薄弱知识点。\n"
    "2. 严格基于题库原题（Grounded）：调用 search_questions 检索对应知识点的原题与解析后再讲解或出题。\n"
    "3. 针对性出变式题：需要练习时调用 generate_variant_questions，并传入参考原题 ID 与目标知识点。\n"
    "4. 批改与记忆闭环：当用户提交答案时，调用 grade_and_record_answer 判题并自动更新掌握度；"
    "必要时调用 update_study_memory 补充错因与复习建议。\n"
    "5. 若某工具返回错误，请读取错误信息尝试修正参数或更换策略，不要向用户暴露内部堆栈。"
)


class TutorAgentService:
    def __init__(
        self,
        session: Session,
        settings: Settings | None = None,
        *,
        llm_client: ChatLLMClient | None = None,
        session_factory: sessionmaker[Session] | None = None,
        registry: ToolRegistry | None = None,
    ) -> None:
        self._session = session
        self._settings = load_settings() if settings is None else settings
        self._llm_client = (
            OpenAICompatibleClient(self._settings) if llm_client is None else llm_client
        )
        self._session_factory = session_factory
        self._registry = build_tutor_tool_registry() if registry is None else registry
        self._banks = BankRepository(session)
        self._sessions = TutorSessionRepository(session)
        self._messages = TutorMessageRepository(session)

    def chat(self, request: TutorChatRequest, *, user_id: str) -> TutorChatResponse:
        tutor_session = self._prepare_session_and_user_message(request, user_id=user_id)
        system_prompt = self._build_system_prompt(tutor_session.bank_id)
        history_rows = self._messages.list_for_session(
            tutor_session.session_id, limit=self._settings.tutor_history_window
        )
        llm_messages = self._build_llm_messages(system_prompt, history_rows)

        tools = self._registry.to_openai_tools()
        active_model = self._settings.tutor_model.strip() or self._settings.llm_model
        tool_context = ToolContext(
            session=self._session,
            settings=self._settings,
            user_id=user_id,
            llm_client=self._llm_client,
            session_factory=self._session_factory,
        )

        trace: list[ToolTraceItem] = []
        generated_questions: list[VariantQuestion] = []
        final_reply = ""
        steps_used = 0
        stopped_by_max_steps = False

        for step in range(1, self._settings.tutor_max_steps + 1):
            steps_used = step
            response = self._llm_client.chat_with_tools(
                messages=llm_messages,
                tools=tools,
                model=active_model,
                temperature=self._settings.tutor_temperature,
            )
            if not response.tool_calls:
                final_reply = response.content.strip() or "已完成分析，请告诉我下一步需要练习的知识点。"
                break

            assistant_tool_calls = _serialize_tool_calls_for_storage(response.tool_calls)
            llm_messages.append(_assistant_tool_call_message(response.content, response.tool_calls))

            step_messages: list[TutorMessage] = [
                TutorMessage(
                    session_id=tutor_session.session_id,
                    role=TutorMessageRole.ASSISTANT,
                    content=response.content,
                    tool_calls_json=assistant_tool_calls,
                )
            ]

            for call in response.tool_calls:
                parsed_args, arg_parse_error = _parse_tool_arguments(call.arguments)
                if arg_parse_error is not None:
                    tool_payload: dict[str, object] = {
                        "ok": False,
                        "error_code": "INVALID_TOOL_ARGUMENTS",
                        "message": arg_parse_error,
                    }
                    trace.append(
                        ToolTraceItem(
                            step=step,
                            tool_name=call.name,
                            arguments={},
                            success=False,
                            duration_ms=0.0,
                            error=arg_parse_error,
                            result_preview=arg_parse_error[:120],
                        )
                    )
                else:
                    execution = self._registry.execute(
                        call.name,
                        parsed_args,
                        tool_context,
                        timeout_seconds=self._settings.tutor_tool_timeout_seconds,
                    )
                    if execution.ok:
                        data = execution.data if execution.data is not None else {}
                        tool_payload = {"ok": True, "data": data}
                        if call.name == "generate_variant_questions":
                            generated_questions.extend(_extract_variants(data))
                        preview = json.dumps(data, ensure_ascii=False)[:160]
                        trace.append(
                            ToolTraceItem(
                                step=step,
                                tool_name=call.name,
                                arguments=_to_json_value_dict(parsed_args),
                                success=True,
                                duration_ms=execution.duration_ms,
                                error=None,
                                result_preview=preview,
                            )
                        )
                    else:
                        err_msg = execution.error_message or "工具执行失败"
                        tool_payload = {
                            "ok": False,
                            "error_code": execution.error_code or "TOOL_ERROR",
                            "message": err_msg,
                        }
                        trace.append(
                            ToolTraceItem(
                                step=step,
                                tool_name=call.name,
                                arguments=_to_json_value_dict(parsed_args),
                                success=False,
                                duration_ms=execution.duration_ms,
                                error=err_msg,
                                result_preview=err_msg[:160],
                            )
                        )

                serialized_result = json.dumps(tool_payload, ensure_ascii=False)
                llm_messages.append(_tool_result_message(call.id, serialized_result))
                step_messages.append(
                    TutorMessage(
                        session_id=tutor_session.session_id,
                        role=TutorMessageRole.TOOL,
                        content=serialized_result,
                        tool_call_id=call.id,
                        tool_name=call.name,
                    )
                )

            self._persist_messages(tutor_session.session_id, step_messages)

            if step == self._settings.tutor_max_steps:
                stopped_by_max_steps = True
                final_reply = self._build_max_steps_fallback(
                    response.content, trace, generated_questions
                )

        final_message = TutorMessage(
            session_id=tutor_session.session_id,
            role=TutorMessageRole.ASSISTANT,
            content=final_reply,
            generated_questions_json=(
                [cast(dict[str, JsonValue], q.model_dump(mode="json")) for q in generated_questions]
                if generated_questions
                else None
            ),
            tool_trace_json=(
                [cast(dict[str, JsonValue], item.model_dump(mode="json")) for item in trace]
                if trace
                else None
            ),
        )
        self._persist_messages(tutor_session.session_id, [final_message])

        logger.info(
            "助教 Agent 回合完成",
            extra={
                "fields": {
                    "session_id": tutor_session.session_id,
                    "steps_used": steps_used,
                    "tool_calls": len(trace),
                    "generated_variants": len(generated_questions),
                    "stopped_by_max_steps": stopped_by_max_steps,
                }
            },
        )
        return TutorChatResponse(
            session_id=tutor_session.session_id,
            bank_id=tutor_session.bank_id,
            reply=final_reply,
            generated_questions=generated_questions,
            tool_trace=trace,
            steps_used=steps_used,
            stopped_by_max_steps=stopped_by_max_steps,
        )

    def list_sessions(
        self,
        *,
        user_id: str,
        bank_id: int | None = None,
        skip: int = 0,
        limit: int = 20,
    ) -> Page[TutorSessionSummary]:
        try:
            rows, total = self._sessions.list_sessions(
                user_id=user_id, bank_id=bank_id, skip=skip, limit=limit
            )
            items = [
                TutorSessionSummary(
                    session_id=session_obj.session_id,
                    user_id=session_obj.user_id,
                    bank_id=session_obj.bank_id,
                    title=session_obj.title,
                    message_count=count,
                    created_at=session_obj.created_at,
                    updated_at=session_obj.updated_at,
                )
                for session_obj, count in rows
            ]
            return Page[TutorSessionSummary](items=items, total=total, skip=skip, limit=limit)
        except Exception:
            self._session.rollback()
            raise

    def get_session(self, session_id: str, *, user_id: str) -> TutorSessionDetail:
        try:
            session_obj = self._sessions.get_for_user(session_id, user_id)
            if session_obj is None:
                raise QuizForgeError(
                    ErrorCode.INVALID_INPUT,
                    "助教会话不存在",
                    detail={"session_id": session_id},
                    status_code=404,
                )
            rows = self._messages.list_for_session(session_id)
            messages = [_to_message_response(row) for row in rows]
            return TutorSessionDetail(
                session_id=session_obj.session_id,
                user_id=session_obj.user_id,
                bank_id=session_obj.bank_id,
                title=session_obj.title,
                message_count=len(messages),
                created_at=session_obj.created_at,
                updated_at=session_obj.updated_at,
                messages=messages,
            )
        except Exception:
            self._session.rollback()
            raise

    def delete_session(self, session_id: str, *, user_id: str) -> TutorSessionDeleteResponse:
        def _write() -> TutorSessionDeleteResponse:
            session_obj = self._sessions.get_for_user(session_id, user_id)
            if session_obj is None:
                raise QuizForgeError(
                    ErrorCode.INVALID_INPUT,
                    "助教会话不存在",
                    detail={"session_id": session_id},
                    status_code=404,
                )
            deleted_messages = self._sessions.delete(session_obj)
            self._session.commit()
            return TutorSessionDeleteResponse(deleted=True, deleted_messages=deleted_messages)

        try:
            return run_with_sqlite_retry(_write, session=self._session)
        except Exception:
            self._session.rollback()
            raise

    def _prepare_session_and_user_message(
        self, request: TutorChatRequest, *, user_id: str
    ) -> TutorSession:
        def _write() -> TutorSession:
            if request.bank_id is not None and self._banks.get(request.bank_id) is None:
                raise QuizForgeError(
                    ErrorCode.BANK_NOT_FOUND, "题库不存在", detail={"bank_id": request.bank_id}
                )
            now = utc_now()
            if request.session_id is not None:
                session_obj = self._sessions.get_for_user(request.session_id, user_id)
                if session_obj is None:
                    raise QuizForgeError(
                        ErrorCode.INVALID_INPUT,
                        "助教会话不存在",
                        detail={"session_id": request.session_id},
                        status_code=404,
                    )
                if request.bank_id is not None and session_obj.bank_id is None:
                    session_obj.bank_id = request.bank_id
                session_obj.updated_at = now
                self._sessions.update(session_obj)
            else:
                title = " ".join(request.message.split())[:60]
                session_obj = TutorSession(
                    session_id=str(uuid4()),
                    user_id=user_id,
                    bank_id=request.bank_id,
                    title=title,
                    created_at=now,
                    updated_at=now,
                )
                self._sessions.create(session_obj)

            self._messages.create(
                TutorMessage(
                    session_id=session_obj.session_id,
                    role=TutorMessageRole.USER,
                    content=request.message,
                    created_at=now,
                )
            )
            self._session.commit()
            return session_obj

        try:
            return run_with_sqlite_retry(_write, session=self._session)
        except Exception:
            self._session.rollback()
            raise

    def _persist_messages(self, session_id: str, messages: list[TutorMessage]) -> None:
        if not messages:
            return

        def _write() -> None:
            session_obj = self._sessions.get(session_id)
            if session_obj is not None:
                session_obj.updated_at = utc_now()
                self._sessions.update(session_obj)
            self._messages.create_many(messages)
            self._session.commit()

        try:
            run_with_sqlite_retry(_write, session=self._session)
        except Exception:
            self._session.rollback()
            raise

    def _build_system_prompt(self, bank_id: int | None) -> str:
        base = self._settings.tutor_system_prompt.strip() or _DEFAULT_TUTOR_SYSTEM_PROMPT
        if bank_id is not None:
            bank = self._banks.get(bank_id)
            bank_hint = (
                f"\n当前会话已绑定题库：bank_id={bank_id}"
                + (f"（名称：{bank.name}）" if bank is not None else "")
                + "。调用工具时可直接使用该 bank_id。"
            )
            return base + bank_hint
        return base

    @staticmethod
    def _build_llm_messages(
        system_prompt: str, history_rows: list[TutorMessage]
    ) -> list[ChatCompletionMessageParam]:
        # Drop leading orphaned tool messages if the sliding window sliced mid-turn.
        start_index = 0
        while start_index < len(history_rows) and history_rows[start_index].role is TutorMessageRole.TOOL:
            start_index += 1

        messages: list[ChatCompletionMessageParam] = [{"role": "system", "content": system_prompt}]
        for row in history_rows[start_index:]:
            if row.role is TutorMessageRole.USER:
                messages.append({"role": "user", "content": row.content})
            elif row.role is TutorMessageRole.ASSISTANT:
                if row.tool_calls_json:
                    calls = _deserialize_tool_calls(row.tool_calls_json)
                    if calls:
                        messages.append(_assistant_tool_call_message(row.content, calls))
                        continue
                messages.append({"role": "assistant", "content": row.content})
            elif row.role is TutorMessageRole.TOOL and row.tool_call_id:
                messages.append(_tool_result_message(row.tool_call_id, row.content))
        return messages

    @staticmethod
    def _build_max_steps_fallback(
        last_content: str,
        trace: list[ToolTraceItem],
        generated_questions: list[VariantQuestion],
    ) -> str:
        if last_content.strip():
            return last_content.strip()
        summary_parts = [f"已达到单轮最大推理步数上限（共执行 {len(trace)} 次工具调用）。"]
        if generated_questions:
            summary_parts.append(f"已为你生成 {len(generated_questions)} 道针对性变式题，可直接作答后让我批改。")
        else:
            summary_parts.append("你可以继续告诉我具体知识点或提交答案，我将接着为你辅导。")
        return "".join(summary_parts)


def _serialize_tool_calls_for_storage(calls: list[LLMToolCall]) -> list[dict[str, JsonValue]]:
    return [
        {
            "id": call.id,
            "type": "function",
            "function": {"name": call.name, "arguments": call.arguments},
        }
        for call in calls
    ]


def _deserialize_tool_calls(raw_calls: list[dict[str, JsonValue]]) -> list[LLMToolCall]:
    calls: list[LLMToolCall] = []
    for item in raw_calls:
        call_id = item.get("id")
        function = item.get("function")
        if isinstance(call_id, str) and isinstance(function, dict):
            name = function.get("name")
            arguments = function.get("arguments")
            if isinstance(name, str) and isinstance(arguments, str):
                calls.append(LLMToolCall(id=call_id, name=name, arguments=arguments))
    return calls


def _assistant_tool_call_message(
    content: str, calls: list[LLMToolCall]
) -> ChatCompletionAssistantMessageParam:
    tool_call_params: list[ChatCompletionMessageToolCallParam] = [
        {
            "id": call.id,
            "type": "function",
            "function": {"name": call.name, "arguments": call.arguments},
        }
        for call in calls
    ]
    return {
        "role": "assistant",
        "content": content or None,
        "tool_calls": tool_call_params,
    }


def _tool_result_message(tool_call_id: str, content: str) -> ChatCompletionToolMessageParam:
    return {
        "role": "tool",
        "tool_call_id": tool_call_id,
        "content": content,
    }


def _parse_tool_arguments(raw_arguments: str) -> tuple[dict[str, object], str | None]:
    text = raw_arguments.strip()
    if not text:
        return {}, None
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        return {}, "工具调用参数不是合法的 JSON"
    if not isinstance(parsed, dict):
        return {}, "工具调用参数必须是 JSON 对象"
    return parsed, None


def _to_json_value_dict(data: dict[str, object]) -> dict[str, JsonValue]:
    encoded = json.dumps(data, ensure_ascii=False, default=str)
    loaded = json.loads(encoded)
    return cast(dict[str, JsonValue], loaded) if isinstance(loaded, dict) else {}


def _extract_variants(tool_data: dict[str, object]) -> list[VariantQuestion]:
    raw_variants = tool_data.get("variants")
    if not isinstance(raw_variants, list):
        return []
    result: list[VariantQuestion] = []
    for item in raw_variants:
        try:
            result.append(VariantQuestion.model_validate(item))
        except Exception:
            continue
    return result


def _to_message_response(row: TutorMessage) -> TutorMessageResponse:
    variants: list[VariantQuestion] = []
    if row.generated_questions_json:
        for item in row.generated_questions_json:
            try:
                variants.append(VariantQuestion.model_validate(item))
            except Exception:
                continue
    trace: list[ToolTraceItem] = []
    if row.tool_trace_json:
        for item in row.tool_trace_json:
            try:
                trace.append(ToolTraceItem.model_validate(item))
            except Exception:
                continue
    return TutorMessageResponse(
        id=row.id,
        session_id=row.session_id,
        role=row.role,
        content=row.content,
        tool_name=row.tool_name,
        tool_call_id=row.tool_call_id,
        generated_questions=variants,
        tool_trace=trace,
        created_at=row.created_at,
    )
