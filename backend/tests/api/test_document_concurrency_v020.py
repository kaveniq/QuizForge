"""dc62554 regressions: concurrent duplicate import and concurrent failure recovery."""

from __future__ import annotations

import threading
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.engine import Engine

from quizforge.api.deps import get_db, get_settings
from quizforge.api.documents import get_extraction_service, router as documents_router
from quizforge.config import Settings
from quizforge.init_db import create_data_directories
from quizforge.persistence.database import Base, create_database_engine, create_session_factory
from quizforge.persistence.models import Document, Question
from quizforge.services.bank_service import BankService
from quizforge.services.extraction_service import ExtractionService
from tests.api.test_documents_api import _docx
from tests.conftest import FakeLLMClient, create_test_app
from tests.helpers import wait_job


@pytest.fixture
def sqlite_file_db(tmp_path: Path) -> Iterator[tuple[Settings, Engine]]:
    db_file = tmp_path / "concurrent.db"
    settings = Settings(
        _env_file=None,
        data_dir=tmp_path,
        database_url=f"sqlite:///{db_file.as_posix()}",
        llm_api_key="",
        log_level="INFO",
        cors_origins="http://localhost:5173",
    )
    create_data_directories(settings)
    engine = create_database_engine(settings.database_url)
    Base.metadata.create_all(engine)
    try:
        yield settings, engine
    finally:
        engine.dispose()


def _documents_app(settings: Settings, engine: Engine, llm: FakeLLMClient) -> FastAPI:
    application = create_test_app(settings, engine, documents_router)

    def override_extraction_service(
        db=Depends(get_db),
        active_settings=Depends(get_settings),
    ) -> ExtractionService:
        return ExtractionService(db, active_settings, llm_client=llm)

    application.dependency_overrides[get_extraction_service] = override_extraction_service
    return application


def test_concurrent_duplicate_upload_one_success_one_409(
    sqlite_file_db: tuple[Settings, Engine],
) -> None:
    settings, engine = sqlite_file_db
    barrier = threading.Barrier(2)

    with create_session_factory(engine)() as session:
        bank_id = BankService(session, settings).create_bank("并发上传").id
        session.commit()

    filename, content, mime = _docx("simple_10_single.docx")
    payload = {"bank_id": bank_id}
    files = {"file": (filename, content, mime)}

    results: list[tuple[int, dict]] = []

    def post_upload() -> int:
        # One app (and one import manager / event loop) per simulated process.
        app = _documents_app(settings, engine, FakeLLMClient())
        with TestClient(app, raise_server_exceptions=False) as client:
            barrier.wait(timeout=10)
            response = client.post("/api/v1/documents", data=payload, files=files)
            if response.status_code == 202:
                wait_job(client, response.json()["job_id"])
            results.append((response.status_code, response.json()))
            return response.status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = list(pool.map(lambda _: post_upload(), range(2)))

    # v0.4.0: the race is decided when the upload is accepted (202 vs 409).
    assert sorted(statuses) == [202, 409]
    with create_session_factory(engine)() as session:
        assert session.scalar(select(func.count()).select_from(Document)) == 1
        assert session.scalar(select(func.count()).select_from(Question)) > 0


def test_concurrent_recover_failure_creates_single_question(
    sqlite_file_db: tuple[Settings, Engine],
    fake_llm_client: FakeLLMClient,
) -> None:
    settings, engine = sqlite_file_db
    app = _documents_app(settings, engine, fake_llm_client)

    with create_session_factory(engine)() as session:
        bank_id = BankService(session, settings).create_bank("并发补录").id
        session.commit()

    filename, content, mime = _docx("mixed_types.docx")
    with TestClient(app, raise_server_exceptions=False) as client:
        created = client.post(
            "/api/v1/documents",
            data={"bank_id": bank_id},
            files={"file": (filename, content, mime)},
        )
        assert created.status_code == 202
        document_id = created.json()["document_id"]
        wait_job(client, created.json()["job_id"])
        failures = client.get(f"/api/v1/documents/{document_id}/extraction-failures").json()
        failure_id = next(item["id"] for item in failures["items"] if item["status"] == "pending")

    with create_session_factory(engine)() as session:
        before_questions = session.scalar(select(func.count()).select_from(Question)) or 0

    recover_body = {
        "type": "single",
        "stem": "并发补录题干",
        "options": [{"key": "A", "text": "甲"}, {"key": "B", "text": "乙"}],
        "answer": "A",
        "analysis": "",
    }
    barrier = threading.Barrier(2)
    lock = threading.Lock()
    question_ids: list[int] = []

    def recover_once() -> int:
        with TestClient(app, raise_server_exceptions=False) as client:
            barrier.wait(timeout=10)
            response = client.post(
                f"/api/v1/documents/{document_id}/extraction-failures/{failure_id}/recover",
                json=recover_body,
            )
            assert response.status_code == 200
            question_id = response.json()["question"]["id"]
            with lock:
                question_ids.append(question_id)
            return question_id

    with ThreadPoolExecutor(max_workers=2) as pool:
        pool.map(lambda _: recover_once(), range(2))

    assert len(set(question_ids)) == 1
    with create_session_factory(engine)() as session:
        assert session.scalar(select(func.count()).select_from(Question)) == before_questions + 1