"""v0.2.0 acceptance: failure details, legacy migration, recovery, and list counts (FR-02–FR-06)."""

from __future__ import annotations

import json
from collections.abc import Iterator
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from quizforge.api.deps import get_db, get_settings
from quizforge.api.documents import get_extraction_service, router as documents_router
from quizforge.config import Settings
from quizforge.init_db import upgrade_database
from quizforge.persistence.database import create_database_engine, create_session_factory
from quizforge.persistence.models import ExtractionFailureRecord, Question
from quizforge.services.bank_service import BankService
from quizforge.services.extraction_service import ExtractionService
from tests.api.test_documents_api import _docx, _error
from tests.conftest import FakeLLMClient, create_test_app
from tests.helpers import wait_job

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
MIGRATIONS = (
    Path(__file__).resolve().parents[2] / "quizforge" / "persistence" / "migrations"
)


def _migration_config() -> Config:
    config = Config()
    config.set_main_option(
        "script_location",
        str(MIGRATIONS).replace("%", "%%"),
    )
    return config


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


def _import_partial(
    documents_client: TestClient,
    db_session: Session,
    test_settings: Settings,
    bank_name: str = "v020补录",
) -> tuple[int, int, int]:
    bank_id = BankService(db_session, test_settings).create_bank(bank_name).id
    db_session.commit()
    filename, content, mime = _docx("mixed_types.docx")
    created = documents_client.post(
        "/api/v1/documents",
        data={"bank_id": bank_id},
        files={"file": (filename, content, mime)},
    )
    assert created.status_code == 202
    body = created.json()
    document_id = body["document_id"]
    job = wait_job(documents_client, body["job_id"])
    assert job["failed_items_count"] >= 1
    failures = documents_client.get(f"/api/v1/documents/{document_id}/extraction-failures")
    assert failures.status_code == 200
    items = failures.json()["items"]
    assert items
    pending = next(item for item in items if item["status"] == "pending")
    return bank_id, document_id, pending["id"]


def test_v020_list_documents_exposes_recovery_counts(
    documents_client: TestClient, db_session: Session, test_settings: Settings
) -> None:
    bank_id, document_id, failure_id = _import_partial(
        documents_client, db_session, test_settings, bank_name="计数题库",
    )

    listing = documents_client.get(f"/api/v1/banks/{bank_id}/documents")
    assert listing.status_code == 200
    item = listing.json()["items"][0]
    assert item["id"] == document_id
    assert set(item) >= {
        "bank_id", "pending_count", "recovered_count", "unavailable_count",
        "question_count", "failed_count",
    }
    assert item["pending_count"] >= 1
    assert item["recovered_count"] == 0
    assert item["unavailable_count"] == max(item["failed_count"] - item["pending_count"], 0)

    recover = documents_client.post(
        f"/api/v1/documents/{document_id}/extraction-failures/{failure_id}/recover",
        json={
            "type": "single",
            "stem": "补录题干",
            "options": [{"key": "A", "text": "对"}, {"key": "B", "text": "错"}],
            "answer": "A",
            "analysis": "",
        },
    )
    assert recover.status_code == 200

    updated = documents_client.get(f"/api/v1/banks/{bank_id}/documents").json()["items"][0]
    assert updated["recovered_count"] == 1
    assert updated["pending_count"] == item["pending_count"] - 1


def test_v020_extraction_failures_page_fields(
    documents_client: TestClient, db_session: Session, test_settings: Settings
) -> None:
    _, document_id, _ = _import_partial(documents_client, db_session, test_settings)
    page = documents_client.get(f"/api/v1/documents/{document_id}/extraction-failures").json()
    assert page["total"] == len(page["items"])
    assert set(page["document"]) >= {"pending_count", "recovered_count", "unavailable_count"}
    detail = page["items"][0]
    assert set(detail) >= {
        "id", "reason", "excerpt", "source_excerpt", "recognized", "status", "recovered_question_id",
    }
    assert detail["status"] in {"pending", "recovered"}
    assert "question_no" in detail["recognized"]


def test_v020_legacy_migration_imports_report_rows_without_source_excerpt(
    tmp_path: Path, test_settings: Settings
) -> None:
    db_path = tmp_path / "legacy-v010.db"
    url = f"sqlite:///{db_path.as_posix()}"
    engine = create_database_engine(url)
    config = _migration_config()
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "001")

    report = json.dumps([{"reason": "简答题，不支持", "excerpt": "3. 开放题……"}], ensure_ascii=False)
    now = datetime.now(UTC).replace(tzinfo=None).isoformat(sep=" ")
    file_hash = sha256(b"legacy-doc").hexdigest()
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO banks (name, created_at, updated_at) VALUES ('旧库', :now, :now)"
            ),
            {"now": now},
        )
        connection.execute(
            text(
                """
                INSERT INTO documents (
                    bank_id, filename, file_hash, file_path, status,
                    question_count, failed_count, extraction_report, created_at
                ) VALUES (
                    1, 'legacy.docx', :hash, 'uploads/1_legacy.docx', 'partial',
                    2, 3, :report, :now
                )
                """
            ),
            {"hash": file_hash, "report": report, "now": now},
        )

    upgrade_database(engine)

    with create_session_factory(engine)() as session:
        rows = session.scalars(select(ExtractionFailureRecord)).all()
        assert len(rows) == 1
        assert rows[0].source_excerpt is None
        assert rows[0].recognized is None

        legacy_settings = test_settings.model_copy(update={"database_url": url})
        service = ExtractionService(session, legacy_settings)
        summary = service.list_documents(1).items[0]
        assert summary.failed_count == 3
        assert summary.pending_count == 1
        assert summary.unavailable_count == 2

        page = service.list_extraction_failures(summary.id)
        item = page.items[0]
        assert item.source_excerpt is None
        assert item.status.value == "pending"
    engine.dispose()


def test_v020_recover_validation_does_not_persist_question(
    documents_client: TestClient,
    db_session: Session,
    test_settings: Settings,
    db_engine: Engine,
) -> None:
    _, document_id, failure_id = _import_partial(documents_client, db_session, test_settings)
    before_count = db_session.scalar(select(func.count()).select_from(Question)) or 0

    invalid = documents_client.post(
        f"/api/v1/documents/{document_id}/extraction-failures/{failure_id}/recover",
        json={
            "type": "single",
            "stem": "无效补录",
            "options": [{"key": "A", "text": "一"}, {"key": "B", "text": "二"}],
            "answer": "Z",
            "analysis": "",
        },
    )
    assert invalid.status_code == 422
    assert _error(invalid)["code"] == "QUESTION_VALIDATION_FAILED"

    db_session.expire_all()
    assert db_session.scalar(select(func.count()).select_from(Question)) == before_count

    failure = documents_client.get(
        f"/api/v1/documents/{document_id}/extraction-failures"
    ).json()["items"]
    pending = next(item for item in failure if item["id"] == failure_id)
    assert pending["status"] == "pending"
    assert pending["recovered_question_id"] is None


def test_v020_recover_retry_returns_same_question_without_duplicate(
    documents_client: TestClient, db_session: Session, test_settings: Settings
) -> None:
    _, document_id, failure_id = _import_partial(documents_client, db_session, test_settings)
    payload = {
        "type": "single",
        "stem": "幂等补录",
        "options": [{"key": "A", "text": "甲"}, {"key": "B", "text": "乙"}],
        "answer": "B",
        "analysis": "解析",
    }
    first = documents_client.post(
        f"/api/v1/documents/{document_id}/extraction-failures/{failure_id}/recover",
        json=payload,
    )
    assert first.status_code == 200
    question_id = first.json()["question"]["id"]
    order_first = first.json()["question"]["order_index"]

    second = documents_client.post(
        f"/api/v1/documents/{document_id}/extraction-failures/{failure_id}/recover",
        json={"type": "judge", "stem": "应被忽略", "options": [], "answer": "", "analysis": ""},
    )
    assert second.status_code == 200
    assert second.json()["question"]["id"] == question_id
    assert second.json()["question"]["order_index"] == order_first
    assert second.json()["failure"]["status"] == "recovered"

    db_session.expire_all()
    questions = db_session.scalars(
        select(Question).where(Question.document_id == document_id).order_by(Question.order_index)
    ).all()
    recovered_rows = [row for row in questions if row.id == question_id]
    assert len(recovered_rows) == 1
    assert recovered_rows[0].stem == "幂等补录"


def test_v020_delete_document_removes_failure_rows(
    documents_client: TestClient,
    db_session: Session,
    test_settings: Settings,
    db_engine: Engine,
) -> None:
    _, document_id, _ = _import_partial(documents_client, db_session, test_settings)
    failures_before = documents_client.get(
        f"/api/v1/documents/{document_id}/extraction-failures"
    ).json()["total"]
    assert failures_before >= 1
    db_session.close()

    deleted = documents_client.delete(f"/api/v1/documents/{document_id}")
    assert deleted.status_code == 200

    with create_session_factory(db_engine)() as session:
        assert session.scalar(select(func.count()).select_from(ExtractionFailureRecord)) == 0