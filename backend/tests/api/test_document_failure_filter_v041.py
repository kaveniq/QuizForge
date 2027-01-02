"""v0.4.1 QA: extraction-failure status filter, pagination, recover sync (FR-02 / FR-05)."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from quizforge.api.deps import get_db, get_settings
from quizforge.api.documents import get_extraction_service, router as documents_router
from quizforge.config import Settings
from quizforge.domain.enums import QuestionType
from quizforge.persistence.models import Document, ExtractionFailureRecord, Question
from quizforge.services.bank_service import BankService
from quizforge.services.extraction_service import ExtractionService
from tests.conftest import FakeLLMClient, create_test_app


@pytest.fixture
def documents_app(
    test_settings: Settings, db_engine, fake_llm_client: FakeLLMClient,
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


def _seed_failures(
    session: Session,
    settings: Settings,
    *,
    total: int,
    recovered: int,
) -> tuple[int, int]:
    bank_id = BankService(session, settings).create_bank("v041-filter").id
    session.flush()
    document = Document(
        bank_id=bank_id,
        filename="filter.docx",
        file_hash="f" * 64,
        file_path="uploads/filter.docx",
        status="partial",
        question_count=0,
        failed_count=total,
    )
    session.add(document)
    session.flush()
    document_id = document.id
    for index in range(total):
        recovered_id = None
        if index < recovered:
            question = Question(
                document_id=document_id,
                order_index=index + 1,
                question_no=f"R{index + 1}",
                type=QuestionType.SINGLE,
                stem="已补录",
                answer="A",
            )
            session.add(question)
            session.flush()
            recovered_id = question.id
        session.add(
            ExtractionFailureRecord(
                document_id=document_id,
                reason=f"reason-{index}",
                excerpt=f"excerpt-{index}",
                source_excerpt=f"source-{index}",
                recovered_question_id=recovered_id,
            )
        )
    session.commit()
    return document_id, total - recovered


def test_failure_list_pending_filter_and_pagination(
    documents_client: TestClient,
    db_session: Session,
    test_settings: Settings,
) -> None:
    document_id, pending_total = _seed_failures(
        db_session, test_settings, total=5, recovered=2,
    )
    base = f"/api/v1/documents/{document_id}/extraction-failures"

    all_page = documents_client.get(base)
    assert all_page.status_code == 200
    body = all_page.json()
    assert body["total"] == 5
    assert len(body["items"]) == 5
    assert body["document"]["failed_count"] == 5
    assert body["document"]["pending_count"] == pending_total
    assert body["document"]["recovered_count"] == 2

    page_one = documents_client.get(base, params={"skip": 0, "limit": 2})
    assert page_one.status_code == 200
    assert page_one.json()["total"] == 5
    assert len(page_one.json()["items"]) == 2

    page_two = documents_client.get(base, params={"skip": 2, "limit": 2})
    assert page_two.json()["total"] == 5
    assert len(page_two.json()["items"]) == 2
    assert page_one.json()["items"][0]["id"] != page_two.json()["items"][0]["id"]

    pending_page = documents_client.get(base, params={"status": "pending"})
    assert pending_page.status_code == 200
    pending_body = pending_page.json()
    assert pending_body["total"] == pending_total
    assert all(item["status"] == "pending" for item in pending_body["items"])

    pending_paged = documents_client.get(
        base, params={"status": "pending", "skip": 0, "limit": 2},
    )
    assert pending_paged.json()["total"] == pending_total
    assert len(pending_paged.json()["items"]) == 2


def test_recover_updates_pending_filter_counts(
    documents_client: TestClient,
    db_session: Session,
    test_settings: Settings,
) -> None:
    document_id, pending_before = _seed_failures(
        db_session, test_settings, total=3, recovered=0,
    )
    base = f"/api/v1/documents/{document_id}/extraction-failures"
    failure_id = documents_client.get(base, params={"status": "pending"}).json()["items"][0]["id"]

    recover = documents_client.post(
        f"{base}/{failure_id}/recover",
        json={
            "type": "single",
            "stem": "补录后题干",
            "options": [{"key": "A", "text": "对"}, {"key": "B", "text": "错"}],
            "answer": "A",
            "analysis": "",
        },
    )
    assert recover.status_code == 200

    after_pending = documents_client.get(base, params={"status": "pending"}).json()
    assert after_pending["total"] == pending_before - 1
    assert after_pending["document"]["pending_count"] == pending_before - 1
    assert after_pending["document"]["recovered_count"] == 1
    assert all(item["id"] != failure_id for item in after_pending["items"])

    after_all = documents_client.get(base).json()
    assert after_all["total"] == 3
    recovered_row = next(item for item in after_all["items"] if item["id"] == failure_id)
    assert recovered_row["status"] == "recovered"