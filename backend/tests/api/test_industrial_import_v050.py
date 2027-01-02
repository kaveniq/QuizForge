"""FR-02/04/05/06, NFR-01/03. Exercise the asynchronous HTTP import and read APIs."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event
from typing import Any
from urllib.parse import quote

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from sqlalchemy import event, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session
from starlette.middleware.base import RequestResponseEndpoint
from starlette.responses import Response

from quizforge.config import Settings
from quizforge.persistence.database import create_session_factory
from quizforge.persistence.models import Document, ExtractionFailureRecord
from tests.api.test_import_async_v040 import open_client
from tests.helpers import make_docx, upload, upload_and_wait, wait_job


def create_bank(client: TestClient) -> int:
    response = client.post("/api/v1/banks", json={"name": "独立验收"})
    assert response.status_code == 201, response.text
    return response.json()["id"]


def test_enumerated_short_answer_stays_with_its_question_after_upload(client: TestClient) -> None:
    first = "1. 选择红色？\nA. 红\nB. 蓝"
    second = "2. 请列出两个步骤。\n答案：1. 开机 2. 登录"
    third = "3. 天空是蓝色。\n答案：对"
    content = make_docx("\n".join((first, second, third)).splitlines())
    _, job = upload_and_wait(client, create_bank(client), "简答步骤.docx", content)
    asset = client.get(f"/api/v1/documents/{job['document_id']}/canonical-text")
    assert asset.status_code == 200
    assert asset.json()["canonical_text"] == "\n\n".join((first, second, third))
    assert asset.json()["cleaning_summary"]["detached_answers_merged"] == 0


def test_detached_analysis_continuation_reaches_correct_stored_question(client: TestClient) -> None:
    content = make_docx([
        "1. 选红色？", "A. 红", "B. 蓝", "2. 选蓝色？", "A. 红", "B. 蓝",
        "参考答案：", "1.A", "解析：红色对应甲。", "2.B",
    ])
    _, job = upload_and_wait(client, create_bank(client), "题答解析.docx", content)
    doc_id = job["document_id"]
    assert job["status"] == "success" and job["rule_extracted_count"] == 2
    assert job["failed_items_count"] == job["llm_extracted_count"] == 0
    asset = client.get(f"/api/v1/documents/{doc_id}/canonical-text").json()
    assert asset["cleaning_summary"]["detached_answers_merged"] == 2
    assert asset["canonical_text"] == (
        "1. 选红色？\nA. 红\nB. 蓝\n答案：A\n解析：红色对应甲。\n\n"
        "2. 选蓝色？\nA. 红\nB. 蓝\n答案：B"
    )
    rows = client.get("/api/v1/assets/questions", params={"document_id": doc_id}).json()["items"]
    assert [(row["question_no"], row["answer"], row["analysis"]) for row in rows] == [
        ("1", "A", "红色对应甲。"), ("2", "B", ""),
    ]


def test_mixed_exam_asset_preview_download_and_progress(
    client: TestClient, db_engine: Engine, dirty_exam: Path,
) -> None:
    bank_id = create_bank(client)
    _, job = upload_and_wait(client, bank_id, dirty_exam.name, dirty_exam.read_bytes())
    doc_id = job["document_id"]
    doc_url = f"/api/v1/documents/{doc_id}"
    assert job["status"] == "success" and job["rule_extracted_count"] == 3
    assert job["failed_items_count"] == job["llm_extracted_count"] == 0
    assert client.get(f"{doc_url}/import-status").json() == job
    listing = client.get(f"/api/v1/banks/{bank_id}/documents").json()["items"][0]
    detail = client.get(f"{doc_url}/extraction-failures").json()["document"]
    for summary in (job, listing, listing["latest_import_job"], detail, detail["latest_import_job"]):
        assert summary["has_canonical_text"] is True and summary["skipped_duplicate_count"] == 0

    questions = client.get("/api/v1/assets/questions", params={"document_id": doc_id}).json()["items"]
    assert [(q["order_index"], q["question_no"], q["stem"], q["answer"]) for q in questions] == [
        (1, "1", "选择协议的英文名称？", "A"),
        (2, "2", "选择蓝色？", "B"),
        (3, "3", "雪是____色。", [["白"]]),
    ]
    assert [[option["text"] for option in q["options"]] for q in questions] == [
        ["protocol", "route"], ["红", "蓝"], [],
    ]
    url = f"{doc_url}/canonical-text"
    preview = client.get(url)
    assert preview.status_code == 200
    asset = preview.json()
    assert set(asset) == {"document_id", "filename", "has_canonical_text", "canonical_text", "cleaned_at", "cleaning_summary"}
    assert (asset["document_id"], asset["filename"], asset["has_canonical_text"]) == (doc_id, dirty_exam.name, True)
    expected = ("1. 选择协议的英文名称？\nA. protocol\nB. route\n答案：A\n\n"
                "2. 选择蓝色？ | A. 红\nB. 蓝\n答案：B\n\n3. 雪是____色。\n答案：白")
    assert asset["canonical_text"] == expected and asset["cleaned_at"]
    assert asset["cleaning_summary"]["detached_answers_merged"] == 3
    with create_session_factory(db_engine)() as session:
        document = session.get_one(Document, doc_id)
        assert document.canonical_text == expected and document.cleaning_summary == asset["cleaning_summary"]
    for ext, mime in (("md", "text/markdown"), ("txt", "text/plain")):
        download = client.get(url, params={"download": True, "format": ext})
        assert download.status_code == 200 and download.content == expected.encode("utf-8")
        assert download.headers["content-type"] == f"{mime}; charset=utf-8"
        disposition = download.headers["content-disposition"]
        assert disposition.startswith('attachment; filename="') and f'.{ext}"' in disposition
        assert f"filename*=UTF-8''{quote(dirty_exam.stem)}.{ext}" in disposition


def test_missing_asset_and_legacy_document_preview(client: TestClient, db_session: Session) -> None:
    bank_id = create_bank(client)
    legacy = Document(bank_id=bank_id, filename="旧.docx", file_hash="a" * 64, file_path="uploads/old.docx")
    db_session.add(legacy)
    db_session.commit()
    url = f"/api/v1/documents/{legacy.id}/canonical-text"
    response = client.get(url)
    assert response.status_code == 200
    assert response.json() == {"document_id": legacy.id, "filename": "旧.docx", "has_canonical_text": False,
                               "canonical_text": None, "cleaning_summary": None, "cleaned_at": None}
    for path in (url + "?download=true", "/api/v1/documents/9999/canonical-text",
                 "/api/v1/documents/9999/canonical-text?download=true"):
        response = client.get(path)
        assert response.status_code == 404 and response.json()["error"]["code"] == "DOCUMENT_NOT_FOUND"


@pytest.mark.parametrize("chunk_budget, expected_chunks", [(1000, 1), (22, 4)])
def test_dedup_is_separate_from_genuine_pending_failure(
    test_settings: Settings, db_engine: Engine, chunk_budget: int, expected_chunks: int,
) -> None:
    lines = [f"{i}. 天空是蓝色。\n答案：对" for i in range(1, 4)] + ["4. 缺失答案的片段"]
    with open_client(test_settings, db_engine, None, extract_chunk_chars=chunk_budget, extract_chunk_overlap=0) as client:
        bank_id = create_bank(client)
        _, job = upload_and_wait(client, bank_id, "重复.docx", make_docx(lines))
        doc_id = job["document_id"]
        failures = client.get(f"/api/v1/documents/{doc_id}/extraction-failures?status=pending").json()
        listing = client.get(f"/api/v1/banks/{bank_id}/documents").json()["items"][0]
        assert job["total_chunks"] == expected_chunks
        assert job["status"] == "partial" and job["created_questions_count"] == job["failed_items_count"] == 1
        for summary in (job, failures["document"], listing, listing["latest_import_job"]):
            assert summary["skipped_duplicate_count"] == 2 and summary["has_canonical_text"] is True
        assert listing["failed_count"] == listing["pending_count"] == failures["total"] == 1
        with create_session_factory(db_engine)() as session:
            row = session.scalars(select(ExtractionFailureRecord)).one()
            assert row.document_id == doc_id and row.source_excerpt == lines[-1]


@pytest.mark.parametrize(
    ("variable", "value", "counter", "expected", "retained"),
    [
        ("PIPELINE_STRIP_HEADERS_FOOTERS", "false", "stripped_page_number_lines", 0, "Page 2 of 10"),
        ("PIPELINE_STITCH_BROKEN_LINES", "false", "stitched_lines", 0, "proto-\ncol"),
        ("PIPELINE_MERGE_DETACHED_ANSWERS", "false", "detached_answers_merged", 0, "参考答案："),
        ("PIPELINE_HEADER_FOOTER_MIN_REPEAT", "4", "stripped_header_footer_lines", 0, "学院内部资料"),
    ],
)
def test_environment_changes_actual_import(
    monkeypatch: pytest.MonkeyPatch, db_engine: Engine, test_settings: Settings, dirty_exam: Path,
    variable: str, value: str, counter: str, expected: int, retained: str,
) -> None:
    monkeypatch.setenv(variable, value)
    settings = Settings(_env_file=None, data_dir=test_settings.data_dir,
                        database_url=test_settings.database_url, llm_api_key="")
    with open_client(settings, db_engine, None) as client:
        _, job = upload_and_wait(client, create_bank(client), dirty_exam.name, dirty_exam.read_bytes())
        asset = client.get(f"/api/v1/documents/{job['document_id']}/canonical-text").json()
    assert asset["cleaning_summary"][counter] == expected
    assert retained in asset["canonical_text"]


def test_answer_and_edit_overlap_canonical_write_transaction(
    test_app: FastAPI, db_engine: Engine, dirty_exam: Path,
) -> None:
    """Hold a real SQLite write transaction until both HTTP requests have entered the app."""
    locked, release, answering, editing = (Event() for _ in range(4))

    @test_app.middleware("http")
    async def observe_request(request: Request, call_next: RequestResponseEndpoint) -> Response:
        if locked.is_set():
            if request.method == "POST" and request.url.path == "/api/v1/answers":
                answering.set()
            if request.method == "PATCH" and request.url.path.startswith("/api/v1/questions/"):
                editing.set()
        return await call_next(request)

    def hold_canonical_update(_conn: Any, _cursor: Any, sql: str, *_args: Any) -> None:
        if sql.startswith("UPDATE documents SET") and "canonical_text=" in sql:
            locked.set()
            assert release.wait(10), "timed out waiting for concurrent API requests"

    with TestClient(test_app, raise_server_exceptions=False) as client:
        bank_id = create_bank(client)
        _, seed = upload_and_wait(client, bank_id, "seed.docx", make_docx(["1. 种子题。", "答案：对"]))
        quiz = client.get("/api/v1/questions", params={"document_id": seed["document_id"]}).json()
        question_id = quiz["items"][0]["id"]
        url = f"/api/v1/questions/{question_id}"
        event.listen(db_engine, "after_cursor_execute", hold_canonical_update)
        try:
            accepted = upload(client, bank_id, dirty_exam.name, dirty_exam.read_bytes())
            assert accepted.status_code == 202
            with ThreadPoolExecutor(max_workers=2) as pool:
                try:
                    assert locked.wait(10)
                    answer = pool.submit(client.post, "/api/v1/answers",
                                         json={"question_id": question_id, "user_answer": "true"})
                    edit = pool.submit(client.patch, url, json={"analysis": "手工核验"})
                    assert answering.wait(5) and editing.wait(5)
                finally:
                    release.set()
                for pending in (answer, edit):
                    response = pending.result(timeout=15)
                    assert response.status_code == 200, response.text
            assert wait_job(client, accepted.json()["job_id"])["status"] == "success"
            assert client.get(url).json()["analysis"] == "手工核验"
            assert answer.result().json()["is_correct"] is True
        finally:
            release.set()
            event.remove(db_engine, "after_cursor_execute", hold_canonical_update)
