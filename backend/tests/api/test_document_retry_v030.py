"""v0.3.0 failure retry: excerpt guard, resolved skip, LLM path, six-type recover (FR-02 / FR-05)."""

from __future__ import annotations

import json
from collections.abc import Iterator
from datetime import UTC, datetime

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from quizforge.api.deps import get_db, get_settings
from quizforge.api.documents import get_extraction_service, router as documents_router
from quizforge.config import Settings
from quizforge.domain.enums import QuestionType
from quizforge.persistence.database import create_session_factory
from quizforge.persistence.models import Bank, Document, ExtractionFailureRecord, Question
from quizforge.services.bank_service import BankService
from quizforge.services.extraction_service import ExtractionService
from tests.conftest import FakeLLMClient, create_test_app


@pytest.fixture
def documents_app(
    test_settings: Settings, db_engine: Engine, fake_llm_client: FakeLLMClient,
) -> Iterator[FastAPI]:
    application = create_test_app(test_settings, db_engine, documents_router)

    def override_extraction_service(
        db=Depends(get_db),
        settings=Depends(get_settings),
    ) -> ExtractionService:
        return ExtractionService(db, settings, llm_client=fake_llm_client)

    application.dependency_overrides[get_extraction_service] = override_extraction_service
    yield application
    application.dependency_overrides.clear()


@pytest.fixture
def documents_client(documents_app: FastAPI) -> Iterator[TestClient]:
    with TestClient(documents_app, raise_server_exceptions=False) as test_client:
        yield test_client


def _seed_document(session: Session, settings: Settings, name: str = "bank") -> tuple[int, int]:
    bank_id = BankService(session, settings).create_bank(name).id
    session.flush()
    document = Document(
        bank_id=bank_id,
        filename=f"{name}.docx",
        file_hash=f"{bank_id:064x}",
        file_path=f"uploads/{bank_id}.docx",
        status="partial",
        question_count=0,
        failed_count=1,
    )
    session.add(document)
    session.flush()
    return bank_id, document.id


def _add_failure(
    session: Session,
    document_id: int,
    *,
    source_excerpt: str | None,
    recovered: bool = False,
) -> ExtractionFailureRecord:
    recovered_id = None
    retry_ids = None
    if recovered:
        question = Question(
            document_id=document_id,
            order_index=1,
            question_no="R1",
            type=QuestionType.SINGLE,
            stem="已补录",
            answer="A",
        )
        session.add(question)
        session.flush()
        recovered_id = question.id
        retry_ids = [question.id]
    row = ExtractionFailureRecord(
        document_id=document_id,
        reason="测试失败",
        excerpt="片段",
        source_excerpt=source_excerpt,
        recovered_question_id=recovered_id,
        retry_question_ids=retry_ids,
    )
    session.add(row)
    session.flush()
    return row


def test_retry_skipped_no_excerpt_never_calls_llm(
    documents_client: TestClient,
    db_session: Session,
    test_settings: Settings,
    fake_llm_client: FakeLLMClient,
) -> None:
    _, document_id = _seed_document(db_session, test_settings)
    failure = _add_failure(db_session, document_id, source_excerpt=None)
    db_session.commit()

    response = documents_client.post(
        f"/api/v1/documents/{document_id}/extraction-failures/{failure.id}/retry",
    )
    assert response.status_code == 200
    body = response.json()
    assert body["skipped_no_excerpt"] == 1
    assert body["items"][0]["status"] == "skipped_no_excerpt"
    assert fake_llm_client.calls == []


def test_retry_skipped_resolved_is_idempotent(
    documents_client: TestClient,
    db_session: Session,
    test_settings: Settings,
    fake_llm_client: FakeLLMClient,
) -> None:
    _, document_id = _seed_document(db_session, test_settings)
    failure = _add_failure(db_session, document_id, source_excerpt="原文", recovered=True)
    db_session.commit()

    response = documents_client.post(
        f"/api/v1/documents/{document_id}/extraction-failures/{failure.id}/retry",
    )
    assert response.status_code == 200
    assert response.json()["skipped_resolved"] == 1
    assert fake_llm_client.calls == []


def test_retry_with_excerpt_creates_questions(
    documents_client: TestClient,
    db_session: Session,
    db_engine: Engine,
    test_settings: Settings,
    fake_llm_client: FakeLLMClient,
) -> None:
    _, document_id = _seed_document(db_session, test_settings)
    failure = _add_failure(db_session, document_id, source_excerpt="1. 单选题")
    fake_llm_client.responses.append(
        json.dumps(
            {
                "questions": [
                    {
                        "question_no": "1",
                        "type": QuestionType.SINGLE,
                        "stem": "识别题？",
                        "options": [{"key": "A", "text": "甲"}, {"key": "B", "text": "乙"}],
                        "answer": "A",
                        "analysis": "",
                    }
                ],
                "skipped": [],
            },
            ensure_ascii=False,
        )
    )
    db_session.commit()
    failure_id = failure.id
    db_session.close()

    response = documents_client.post(
        f"/api/v1/documents/{document_id}/extraction-failures/{failure_id}/retry",
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["succeeded"] == 1
    assert body["created_questions"] == 1
    with create_session_factory(db_engine)() as check:
        assert check.scalar(select(func.count()).select_from(Question)) == 1


def test_retry_batch_mixed_skips(
    documents_client: TestClient,
    db_session: Session,
    test_settings: Settings,
    fake_llm_client: FakeLLMClient,
) -> None:
    _, document_id = _seed_document(db_session, test_settings)
    _add_failure(db_session, document_id, source_excerpt=None)
    _add_failure(db_session, document_id, source_excerpt="  ")
    resolved = _add_failure(db_session, document_id, source_excerpt="x", recovered=True)
    db_session.commit()

    response = documents_client.post(
        f"/api/v1/documents/{document_id}/extraction-failures/retry",
    )
    assert response.status_code == 200
    body = response.json()
    assert body["skipped_no_excerpt"] == 2
    assert body["skipped_resolved"] == 1
    assert fake_llm_client.calls == []


@pytest.mark.parametrize(
    "payload",
    [
        {
            "type": "fill_blank",
            "stem": "填____",
            "options": [],
            "answer": [["答案"]],
            "analysis": "",
        },
        {
            "type": "term_definition",
            "stem": "术语",
            "options": [],
            "answer": "定义内容",
            "analysis": "",
        },
        {
            "type": "short_answer",
            "stem": "简答",
            "options": [],
            "answer": "要点",
            "key_points": ["采分点"],
            "analysis": "",
        },
    ],
)
def test_manual_recover_new_types(
    documents_client: TestClient,
    db_session: Session,
    test_settings: Settings,
    payload: dict,
) -> None:
    _, document_id = _seed_document(db_session, test_settings, name=payload["type"])
    failure = _add_failure(db_session, document_id, source_excerpt="原文")
    db_session.commit()

    response = documents_client.post(
        f"/api/v1/documents/{document_id}/extraction-failures/{failure.id}/recover",
        json=payload,
    )
    assert response.status_code == 200
    question = response.json()["question"]
    assert question["type"] == payload["type"]


def test_list_failures_includes_retryable_count(
    documents_client: TestClient,
    db_session: Session,
    test_settings: Settings,
) -> None:
    _, document_id = _seed_document(db_session, test_settings)
    _add_failure(db_session, document_id, source_excerpt="有原文")
    _add_failure(db_session, document_id, source_excerpt=None)
    db_session.commit()

    page = documents_client.get(f"/api/v1/documents/{document_id}/extraction-failures").json()
    assert page["document"]["retryable_count"] == 1