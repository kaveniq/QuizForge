"""Independent QA tests for the bank HTTP interface (T-04, FR-01).

`main.py` intentionally does NOT mount `banks.router` yet (Wave 2 merge strategy,
see docs/TASKS.md global rule 9). This module mounts it locally onto the test app.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from quizforge.api.banks import router as banks_router
from quizforge.config import Settings
from quizforge.domain.enums import QuestionType
from quizforge.persistence.models import AnswerRecord, Document, IssueFlag, Question
from quizforge.persistence.repositories import (
    AnswerRecordRepository,
    DocumentRepository,
    IssueFlagRepository,
    QuestionRepository,
)
from quizforge.services.bank_service import BankService
from tests.conftest import create_test_app


@pytest.fixture
def bank_app(test_settings: Settings, db_engine: Engine) -> FastAPI:
    return create_test_app(test_settings, db_engine, banks_router)


@pytest.fixture
def bank_client(bank_app: FastAPI) -> Iterator[TestClient]:
    with TestClient(bank_app, raise_server_exceptions=False) as test_client:
        yield test_client


def _error(response) -> dict:
    body = response.json()
    assert set(body) == {"error"}
    assert set(body["error"]) == {"code", "message", "detail"}
    return body["error"]


# ---------------------------------------------------------------------------
# POST /api/v1/banks
# ---------------------------------------------------------------------------
def test_create_bank_returns_201(bank_client: TestClient) -> None:
    response = bank_client.post("/api/v1/banks", json={"name": "  计算机网络  "})

    assert response.status_code == 201
    body = response.json()
    assert body["name"] == "计算机网络"
    assert body["document_count"] == 0
    assert body["question_count"] == 0
    assert isinstance(body["id"], int)
    assert body["created_at"].endswith("Z")
    assert body["updated_at"].endswith("Z")


@pytest.mark.parametrize("name", ["", "   ", "x" * 51])
def test_create_bank_400_invalid_input(bank_client: TestClient, name: str) -> None:
    response = bank_client.post("/api/v1/banks", json={"name": name})

    assert response.status_code == 400
    error = _error(response)
    assert error["code"] == "INVALID_INPUT"
    assert isinstance(error["detail"], list)


def test_create_bank_409_duplicate_name(bank_client: TestClient) -> None:
    assert bank_client.post("/api/v1/banks", json={"name": "CS101"}).status_code == 201

    response = bank_client.post("/api/v1/banks", json={"name": "cs101"})

    assert response.status_code == 409
    error = _error(response)
    assert error["code"] == "DUPLICATE_BANK_NAME"
    assert error["detail"] == {"name": "cs101"}


# ---------------------------------------------------------------------------
# GET /api/v1/banks
# ---------------------------------------------------------------------------
def test_get_banks_pagination_and_counts(
    bank_client: TestClient, db_session: Session, test_settings: Settings
) -> None:
    service = BankService(db_session, test_settings)
    first = service.create_bank("第一门课")
    service.create_bank("第二门课")

    document = DocumentRepository(db_session).create(
        Document(bank_id=first.id, filename="a.docx", file_hash="1" * 64, file_path="uploads/a.docx")
    )
    QuestionRepository(db_session).create(
        Question(document_id=document.id, order_index=1, type=QuestionType.SINGLE, stem="题干")
    )
    db_session.commit()

    response = bank_client.get("/api/v1/banks")

    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 2
    assert body["skip"] == 0
    assert body["limit"] == 20
    assert [item["name"] for item in body["items"]] == ["第二门课", "第一门课"]

    by_name = {item["name"]: item for item in body["items"]}
    assert (by_name["第一门课"]["document_count"], by_name["第一门课"]["question_count"]) == (1, 1)
    assert (by_name["第二门课"]["document_count"], by_name["第二门课"]["question_count"]) == (0, 0)

    paged = bank_client.get("/api/v1/banks", params={"skip": 1, "limit": 1})
    assert paged.status_code == 200
    paged_body = paged.json()
    assert paged_body["total"] == 2
    assert paged_body["skip"] == 1
    assert paged_body["limit"] == 1
    assert [item["name"] for item in paged_body["items"]] == ["第一门课"]


# ---------------------------------------------------------------------------
# PATCH /api/v1/banks/{bank_id}
# ---------------------------------------------------------------------------
def test_rename_bank_200(bank_client: TestClient) -> None:
    created = bank_client.post("/api/v1/banks", json={"name": "计算机网络"}).json()

    response = bank_client.patch(f"/api/v1/banks/{created['id']}", json={"name": "计算机网络（第2版）"})

    assert response.status_code == 200
    body = response.json()
    assert body["id"] == created["id"]
    assert body["name"] == "计算机网络（第2版）"


def test_rename_bank_400_invalid_input(bank_client: TestClient) -> None:
    created = bank_client.post("/api/v1/banks", json={"name": "计算机网络"}).json()

    response = bank_client.patch(f"/api/v1/banks/{created['id']}", json={"name": ""})

    assert response.status_code == 400
    assert _error(response)["code"] == "INVALID_INPUT"


def test_rename_bank_404_not_found(bank_client: TestClient) -> None:
    response = bank_client.patch("/api/v1/banks/999", json={"name": "新名字"})

    assert response.status_code == 404
    error = _error(response)
    assert error["code"] == "BANK_NOT_FOUND"
    assert error["detail"] == {"bank_id": 999}


def test_rename_bank_409_duplicate_name(bank_client: TestClient) -> None:
    first = bank_client.post("/api/v1/banks", json={"name": "Math101"}).json()
    bank_client.post("/api/v1/banks", json={"name": "CS101"})

    response = bank_client.patch(f"/api/v1/banks/{first['id']}", json={"name": "cs101"})

    assert response.status_code == 409
    assert _error(response)["code"] == "DUPLICATE_BANK_NAME"


# ---------------------------------------------------------------------------
# DELETE /api/v1/banks/{bank_id}
# ---------------------------------------------------------------------------
def test_delete_bank_200_with_exact_counts(
    bank_client: TestClient, db_session: Session, test_settings: Settings
) -> None:
    service = BankService(db_session, test_settings)
    created = service.create_bank("计算机网络")

    document = DocumentRepository(db_session).create(
        Document(bank_id=created.id, filename="a.docx", file_hash="1" * 64, file_path="uploads/a.docx")
    )
    question = QuestionRepository(db_session).create(
        Question(document_id=document.id, order_index=1, type=QuestionType.SINGLE, stem="题干")
    )
    AnswerRecordRepository(db_session).create(AnswerRecord(question_id=question.id, is_correct=False))
    IssueFlagRepository(db_session).create(IssueFlag(question_id=question.id, note="备注"))
    db_session.commit()

    response = bank_client.delete(f"/api/v1/banks/{created.id}")

    assert response.status_code == 200
    assert response.json() == {
        "deleted": True,
        "deleted_documents": 1,
        "deleted_questions": 1,
        "deleted_records": 1,
        "deleted_issues": 1,
    }


def test_delete_bank_404_not_found(bank_client: TestClient) -> None:
    response = bank_client.delete("/api/v1/banks/999")

    assert response.status_code == 404
    error = _error(response)
    assert error["code"] == "BANK_NOT_FOUND"
    assert error["detail"] == {"bank_id": 999}
