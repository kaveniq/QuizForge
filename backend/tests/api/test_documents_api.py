"""Independent QA tests for document import HTTP interface (T-07, FR-02–FR-05).

Mounts `documents.router` locally; does not modify `main.py`.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from quizforge.api.deps import get_db, get_settings
from quizforge.api.documents import get_extraction_service, router as documents_router
from quizforge.config import Settings
from quizforge.domain.enums import DocumentStatus
from quizforge.errors import ErrorCode
from quizforge.persistence.models import Document
from quizforge.services.bank_service import BankService
from quizforge.services.extraction_service import ExtractionService
from tests.conftest import FakeLLMClient, create_test_app
from tests.helpers import make_docx, wait_job

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"


def _error(response) -> dict:
    body = response.json()
    assert set(body) == {"error"}
    return body["error"]


def _docx(name: str = "simple_10_single.docx") -> tuple[str, bytes, str]:
    path = FIXTURES / name
    return (path.name, path.read_bytes(), "application/vnd.openxmlformats-officedocument.wordprocessingml.document")


@pytest.fixture
def documents_app(
    test_settings: Settings, db_engine: Engine, fake_llm_client: FakeLLMClient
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


# ---------------------------------------------------------------------------
# T-A01–T-A04: upload validation errors
# ---------------------------------------------------------------------------
def test_upload_pdf_returns_400_invalid_file_type_no_db_row(
    documents_client: TestClient, db_session: Session, test_settings: Settings
) -> None:
    bank_id = BankService(db_session, test_settings).create_bank("PDF题库").id
    db_session.commit()

    response = documents_client.post(
        "/api/v1/documents",
        data={"bank_id": bank_id},
        files={"file": ("notes.pdf", b"%PDF-1.4", "application/pdf")},
    )

    assert response.status_code == 400
    assert _error(response)["code"] == "INVALID_FILE_TYPE"
    assert db_session.scalar(select(func.count()).select_from(Document)) == 0


def test_upload_oversized_docx_returns_400_file_too_large(
    documents_client: TestClient, db_session: Session, test_settings: Settings
) -> None:
    bank_id = BankService(db_session, test_settings).create_bank("大文件题库").id
    db_session.commit()
    limit = test_settings.max_upload_mb * 1024 * 1024 + 1
    payload = b"x" * limit

    response = documents_client.post(
        "/api/v1/documents",
        data={"bank_id": bank_id},
        files={"file": ("huge.docx", payload, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
    )

    assert response.status_code == 400
    assert _error(response)["code"] == "FILE_TOO_LARGE"
    assert db_session.scalar(select(func.count()).select_from(Document)) == 0


def test_upload_duplicate_docx_returns_409(
    documents_client: TestClient, db_session: Session, test_settings: Settings
) -> None:
    bank_id = BankService(db_session, test_settings).create_bank("重复题库").id
    db_session.commit()
    filename, content, mime = _docx()
    first = documents_client.post(
        "/api/v1/documents",
        data={"bank_id": bank_id},
        files={"file": (filename, content, mime)},
    )
    assert first.status_code == 202
    assert wait_job(documents_client, first.json()["job_id"])["status"] in {"success", "partial"}

    again = documents_client.post(
        "/api/v1/documents",
        data={"bank_id": bank_id},
        files={"file": ("copy.docx", content, mime)},
    )

    assert again.status_code == 409
    error = _error(again)
    assert error["code"] == "DUPLICATE_DOCUMENT"
    detail = error["detail"]
    assert detail["bank_name"] == "重复题库"
    assert detail["filename"] == filename
    assert detail["imported_at"].endswith("Z")


def test_upload_missing_bank_returns_404(
    documents_client: TestClient,
) -> None:
    filename, content, mime = _docx()
    response = documents_client.post(
        "/api/v1/documents",
        data={"bank_id": 99999},
        files={"file": (filename, content, mime)},
    )

    assert response.status_code == 404
    assert _error(response)["code"] == "BANK_NOT_FOUND"


# ---------------------------------------------------------------------------
# Success, extraction failure, list, delete
# ---------------------------------------------------------------------------
def test_upload_success_returns_201_preview_and_report(
    documents_client: TestClient, db_session: Session, test_settings: Settings
) -> None:
    bank_id = BankService(db_session, test_settings).create_bank("成功题库").id
    db_session.commit()
    filename, content, mime = _docx("mixed_types.docx")

    response = documents_client.post(
        "/api/v1/documents",
        data={"bank_id": bank_id},
        files={"file": (filename, content, mime)},
    )

    # v0.4.0: the request only accepts the import; results come from the job endpoints.
    assert response.status_code == 202
    body = response.json()
    assert set(body) == {"document_id", "job_id", "status"}
    assert body["status"] == "queued"
    job = wait_job(documents_client, body["job_id"])
    assert job["status"] in {DocumentStatus.PARTIAL.value, DocumentStatus.SUCCESS.value}
    assert job["created_questions_count"] >= 3
    assert job["document_id"] == body["document_id"]
    db_session.expire_all()
    document = db_session.get(Document, body["document_id"])
    assert document is not None
    assert document.status.value == job["status"]
    assert document.question_count == job["created_questions_count"]


def test_upload_extraction_failed_returns_422(
    documents_client: TestClient,
    db_session: Session,
    test_settings: Settings,
    fake_llm_client: FakeLLMClient,
) -> None:
    invalid = json.dumps({"questions": [{"stem": "bad"}], "skipped": []}, ensure_ascii=False)
    fake_llm_client.responses.extend([invalid, invalid])
    bank_id = BankService(db_session, test_settings).create_bank("失败题库").id
    db_session.commit()
    # No explicit answer marker: rules decline it, so the model fallback is exercised.
    content = make_docx(["1. 没有答案标记的题目", "A. 甲", "B. 乙"])

    response = documents_client.post(
        "/api/v1/documents",
        data={"bank_id": bank_id},
        files={"file": ("bad.docx", content, "application/octet-stream")},
    )

    # v0.4.0: a zero-question extraction no longer fails the request; the job ends as failed.
    assert response.status_code == 202
    job = wait_job(documents_client, response.json()["job_id"])
    assert job["status"] == "failed"
    assert job["created_questions_count"] == 0
    assert job["failed_items_count"] >= 1
    failures = documents_client.get(
        f"/api/v1/documents/{response.json()['document_id']}/extraction-failures"
    ).json()
    assert failures["document"]["status"] == "failed"
    assert failures["items"][0]["source_excerpt"].startswith("1.")


def test_list_and_delete_documents(
    documents_client: TestClient, db_session: Session, test_settings: Settings
) -> None:
    bank_id = BankService(db_session, test_settings).create_bank("列表题库").id
    db_session.commit()
    filename, content, mime = _docx()
    created = documents_client.post(
        "/api/v1/documents",
        data={"bank_id": bank_id},
        files={"file": (filename, content, mime)},
    )
    assert created.status_code == 202
    document_id = created.json()["document_id"]
    wait_job(documents_client, created.json()["job_id"])

    listing = documents_client.get(f"/api/v1/banks/{bank_id}/documents")
    assert listing.status_code == 200
    data = listing.json()
    assert data["total"] == 1
    assert data["items"][0]["id"] == document_id
    assert data["items"][0]["latest_import_job"]["job_id"] == created.json()["job_id"]
    assert data["items"][0]["latest_import_job"]["stage"] == "finished"

    missing_bank = documents_client.get("/api/v1/banks/424242/documents")
    assert missing_bank.status_code == 404
    assert _error(missing_bank)["code"] == "BANK_NOT_FOUND"

    deleted = documents_client.delete(f"/api/v1/documents/{document_id}")
    assert deleted.status_code == 200
    assert deleted.json()["deleted"] is True

    missing = documents_client.delete(f"/api/v1/documents/{document_id}")
    assert missing.status_code == 404
    assert _error(missing)["code"] == "DOCUMENT_NOT_FOUND"