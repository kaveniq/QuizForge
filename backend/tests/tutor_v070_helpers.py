"""Shared fixtures for v0.7.0 tutor / MCP independent QA (offline, mock LLM)."""

from __future__ import annotations

import json
from collections import deque
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from quizforge.config import Settings
from quizforge.domain.enums import DocumentStatus, QuestionType
from quizforge.domain.mastery import derive_knowledge_point
from quizforge.ingestion.llm_client import LLMChatResponse, LLMToolCall
from quizforge.persistence.models import AnswerRecord, Bank, Document, Question
from quizforge.persistence.repositories import (
    AnswerRecordRepository,
    BankRepository,
    DocumentRepository,
    QuestionRepository,
)
from tests.conftest import create_test_app


class FakeTutorLLMClient:
    """Script `chat_with_tools` turns without calling external APIs."""

    def __init__(self) -> None:
        self.responses: deque[LLMChatResponse | Exception] = deque()
        self.chat_calls: list[dict[str, Any]] = []

    def extract(self, text: str, validation_error: str | None = None) -> str:
        raise NotImplementedError("use scripted chat_with_tools for tutor tests")

    def chat_with_tools(
        self,
        messages: list[object],
        tools: list[object] | None = None,
        *,
        model: str | None = None,
        temperature: float | None = None,
        tool_choice: object | None = None,
        timeout_seconds: float | None = None,
    ) -> LLMChatResponse:
        self.chat_calls.append(
            {
                "message_count": len(messages),
                "tool_count": len(tools) if tools else 0,
                "model": model,
            }
        )
        if not self.responses:
            return LLMChatResponse(content="（测试桩）已完成。", tool_calls=[])
        item = self.responses.popleft()
        if isinstance(item, Exception):
            raise item
        return item


def make_tool_response(
    name: str,
    arguments: dict[str, object],
    *,
    call_id: str = "call_1",
    content: str = "",
) -> LLMChatResponse:
    return LLMChatResponse(
        content=content,
        tool_calls=[
            LLMToolCall(
                id=call_id,
                name=name,
                arguments=json.dumps(arguments, ensure_ascii=False),
            )
        ],
    )


def make_variant_payload(
    *,
    source_question_id: int,
    stem: str = "变式：TCP 位于 OSI 哪一层？",
) -> str:
    body = {
        "variants": [
            {
                "type": QuestionType.SINGLE.value,
                "stem": stem,
                "options": [
                    {"key": "A", "text": "传输层"},
                    {"key": "B", "text": "网络层"},
                ],
                "answer": "A",
                "analysis": "TCP 属于传输层协议。",
                "source_question_id": source_question_id,
            }
        ]
    }
    return json.dumps(body, ensure_ascii=False)


def seed_computer_network_bank(session: Session) -> dict[str, object]:
    """题库「计算机网络」+ 错题记录，供助教工具链验收。"""
    bank = BankRepository(session).create(Bank(name="计算机网络"))
    document = DocumentRepository(session).create(
        Document(
            bank_id=bank.id,
            filename="1_计算机网络_期末复习.docx",
            file_hash="c" * 64,
            file_path=f"uploads/{bank.id}_cn.docx",
            status=DocumentStatus.SUCCESS,
            question_count=2,
        )
    )
    q_tcp = QuestionRepository(session).create(
        Question(
            document_id=document.id,
            order_index=1,
            question_no="1",
            type=QuestionType.SINGLE,
            stem="TCP 属于 OSI 哪一层？",
            options=[{"key": "A", "text": "传输层"}, {"key": "B", "text": "网络层"}],
            answer="A",
            analysis="TCP 是传输层协议。",
        )
    )
    q_ip = QuestionRepository(session).create(
        Question(
            document_id=document.id,
            order_index=2,
            question_no="2",
            type=QuestionType.SINGLE,
            stem="IP 地址属于哪一层？",
            options=[{"key": "A", "text": "网络层"}, {"key": "B", "text": "传输层"}],
            answer="A",
            analysis="IP 工作在网络层。",
        )
    )
    AnswerRecordRepository(session).create(
        AnswerRecord(question_id=q_tcp.id, user_answer="B", is_correct=False)
    )
    AnswerRecordRepository(session).create(
        AnswerRecord(question_id=q_ip.id, user_answer="B", is_correct=False)
    )
    session.commit()
    knowledge_point = derive_knowledge_point(document.filename, "")
    return {
        "bank": bank,
        "document": document,
        "questions": [q_tcp, q_ip],
        "knowledge_point": knowledge_point,
    }


@pytest.fixture
def fake_tutor_llm() -> FakeTutorLLMClient:
    return FakeTutorLLMClient()


@pytest.fixture
def tutor_settings(test_settings: Settings) -> Settings:
    return test_settings.model_copy(
        update={
            "tutor_max_steps": 6,
            "tutor_tool_timeout_seconds": 30,
            "mcp_enabled": True,
            "mcp_endpoint_path": "/mcp",
        }
    )


@pytest.fixture
def tutor_app(tutor_settings: Settings, db_engine: Engine, fake_tutor_llm: FakeTutorLLMClient) -> FastAPI:
    app = create_test_app(tutor_settings, db_engine)
    app.state.tutor_llm_client = fake_tutor_llm
    return app


@pytest.fixture
def tutor_client(tutor_app: FastAPI) -> Iterator[TestClient]:
    with TestClient(tutor_app, raise_server_exceptions=False) as client:
        yield client