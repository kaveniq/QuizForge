"""Independent QA API tests for the issues router (T-05, FR-09 / NFR-02).

``main.py`` intentionally does not mount ``issues.router`` yet, so these tests
mount the router onto a local FastAPI app via ``tests.conftest.create_test_app``
without touching ``main.py``. They verify ``docs/05-api-contract.md`` §6 and the
§1.1 error envelope, including the T-A07 acceptance case.
"""

from datetime import datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from quizforge.api.issues import router as issues_router
from quizforge.domain.enums import QuestionType
from quizforge.persistence.models import Bank, Document, IssueFlag, Question
from quizforge.persistence.repositories import (
    BankRepository,
    DocumentRepository,
    IssueFlagRepository,
    QuestionRepository,
)
from tests.conftest import create_test_app


@pytest.fixture
def issues_client(test_settings, db_engine) -> TestClient:
    application = create_test_app(test_settings, db_engine, issues_router)
    with TestClient(application, raise_server_exceptions=False) as test_client:
        yield test_client


def _seed_question(
    session: Session,
    stem: str = "2 + 2 等于多少？",
    bank_name: str = "计算机网络",
) -> tuple[Bank, Document, Question]:
    bank = BankRepository(session).create(Bank(name=bank_name))
    document = DocumentRepository(session).create(
        Document(
            bank_id=bank.id,
            filename="review.docx",
            file_hash=f"{bank.id:064x}",
            file_path=f"uploads/{bank.id}_review.docx",
        )
    )
    question = QuestionRepository(session).create(
        Question(document_id=document.id, order_index=1, type=QuestionType.SINGLE, stem=stem)
    )
    session.commit()
    return bank, document, question


def test_create_issue_returns_201(db_session: Session, issues_client: TestClient) -> None:
    _, _, question = _seed_question(db_session)

    response = issues_client.post(
        "/api/v1/issues", json={"question_id": question.id, "note": "选项疑似截断"}
    )

    assert response.status_code == 201
    body = response.json()
    assert body["question_id"] == question.id
    assert body["note"] == "选项疑似截断"
    assert body["id"] > 0
    assert body["created_at"].endswith("Z")


def test_create_issue_with_empty_note_is_allowed(db_session: Session, issues_client: TestClient) -> None:
    _, _, question = _seed_question(db_session)

    response = issues_client.post("/api/v1/issues", json={"question_id": question.id, "note": ""})

    assert response.status_code == 201
    assert response.json()["note"] == ""


def test_create_issue_rejects_note_over_200_chars(
    db_session: Session, issues_client: TestClient
) -> None:
    _, _, question = _seed_question(db_session)

    response = issues_client.post(
        "/api/v1/issues", json={"question_id": question.id, "note": "备" * 201}
    )

    assert response.status_code == 400
    body = response.json()
    assert set(body) == {"error"}
    assert set(body["error"]) == {"code", "message", "detail"}
    assert body["error"]["code"] == "INVALID_INPUT"


def test_create_issue_question_not_found(
    db_session: Session, issues_client: TestClient
) -> None:
    response = issues_client.post("/api/v1/issues", json={"question_id": 999, "note": ""})

    assert response.status_code == 404
    assert response.json() == {
        "error": {"code": "QUESTION_NOT_FOUND", "message": "题目不存在", "detail": None}
    }


def test_list_issues_returns_paginated_desc_with_provenance(
    db_session: Session, issues_client: TestClient
) -> None:
    bank, _, question = _seed_question(db_session, stem="甲" * 100)
    repo = IssueFlagRepository(db_session)
    repo.create(IssueFlag(question_id=question.id, note="old", created_at=datetime(2026, 1, 1)))
    repo.create(IssueFlag(question_id=question.id, note="mid", created_at=datetime(2026, 1, 2)))
    repo.create(IssueFlag(question_id=question.id, note="new", created_at=datetime(2026, 1, 3)))
    db_session.commit()

    response = issues_client.get("/api/v1/issues", params={"skip": 0, "limit": 2})

    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 3
    assert body["skip"] == 0
    assert body["limit"] == 2
    assert [item["note"] for item in body["items"]] == ["new", "mid"]

    newest = body["items"][0]
    assert newest["bank_id"] == bank.id
    assert newest["bank_name"] == bank.name
    assert newest["stem_excerpt"] == "甲" * 60
    assert len(newest["stem_excerpt"]) == 60


def test_delete_issue_returns_deleted_true(db_session: Session, issues_client: TestClient) -> None:
    _, _, question = _seed_question(db_session)
    issue = IssueFlagRepository(db_session).create(IssueFlag(question_id=question.id, note="note"))
    db_session.commit()

    response = issues_client.delete(f"/api/v1/issues/{issue.id}")

    assert response.status_code == 200
    assert response.json() == {"deleted": True}
    assert db_session.scalar(select(func.count()).select_from(IssueFlag)) == 0
    assert db_session.scalar(
        select(func.count()).select_from(Question).where(Question.id == question.id)
    ) == 1


def test_delete_issue_not_found_returns_404(issues_client: TestClient) -> None:
    """T-A07: 删除不存在的标记返回 404 ISSUE_NOT_FOUND。"""
    response = issues_client.delete("/api/v1/issues/999")

    assert response.status_code == 404
    assert response.json() == {
        "error": {"code": "ISSUE_NOT_FOUND", "message": "标记不存在", "detail": None}
    }
