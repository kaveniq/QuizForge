"""v0.4.0 independent QA: asynchronous import, incremental persistence, progress and recovery.

Everything runs on temporary SQLite files with scripted fake LLM clients (no network).
"""

from __future__ import annotations

import gc
import json
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from quizforge.api.deps import get_db, get_settings
from quizforge.api.documents import get_extraction_service
from quizforge.config import Settings
from quizforge.persistence import import_jobs as import_jobs_module
from quizforge.persistence.database import create_session_factory
from quizforge.persistence.models import Document, ExtractionFailureRecord, ImportJob, Question
from quizforge.services.bank_service import BankService
from quizforge.services.extraction_service import ExtractionService
from tests.conftest import create_test_app
from tests.helpers import make_docx, upload, upload_and_wait, wait_job
from tests.unit.test_pipeline_v040 import RULE_DOC, ScriptedLLM, judge_response

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
TINY_CHUNKS = {"extract_chunk_chars": 14, "extract_chunk_overlap": 0}


def _error(response: Any) -> dict[str, Any]:
    body = response.json()
    assert set(body) == {"error"}
    return body["error"]  # type: ignore[no-any-return]


def _bank(engine: Engine, settings: Settings, name: str = "v040") -> int:
    with create_session_factory(engine)() as session:
        bank_id = BankService(session, settings).create_bank(name).id
        session.commit()
    return bank_id


@contextmanager
def open_client(
    settings: Settings, engine: Engine, llm: Any | None, **overrides: Any,
) -> Iterator[TestClient]:
    active = settings.model_copy(update=overrides) if overrides else settings
    app: FastAPI = create_test_app(active, engine)
    if llm is not None:
        def override(
            db: Session = Depends(get_db), current: Settings = Depends(get_settings),
        ) -> ExtractionService:
            return ExtractionService(db, current, llm_client=llm)

        app.dependency_overrides[get_extraction_service] = override
    with TestClient(app, raise_server_exceptions=False) as client:
        yield client


def _count(engine: Engine, model: type) -> int:
    with create_session_factory(engine)() as session:
        return session.scalar(select(func.count()).select_from(model)) or 0


# ---------------------------------------------------------------------------
# Acceptance: 202, ids, progress while work is still running
# ---------------------------------------------------------------------------
def test_upload_returns_202_within_a_second_while_llm_is_blocked(
    test_settings: Settings, db_engine: Engine,
) -> None:
    release = threading.Event()
    llm = ScriptedLLM(lambda text, _: (release.wait(10), judge_response(text))[1])
    bank_id = _bank(db_engine, test_settings)
    content = make_docx(["1. 需要模型的题目一", "2. 需要模型的题目二"])

    with open_client(test_settings, db_engine, llm) as client:
        started = time.monotonic()
        response = upload(client, bank_id, "slow.docx", content)
        elapsed = time.monotonic() - started

        assert response.status_code == 202
        assert elapsed < 1.0, "contract: accept within 1 second even if the model is slow"
        accepted = response.json()
        assert set(accepted) == {"document_id", "job_id", "status"}
        assert accepted["status"] == "queued"

        # Progress is observable while the model call is still blocked.
        deadline = time.monotonic() + 5
        snapshot: dict[str, Any] = {}
        while time.monotonic() < deadline:
            snapshot = client.get(f"/api/v1/documents/{accepted['document_id']}/import-status").json()
            if snapshot["stage"] == "extract":
                break
            time.sleep(0.02)
        assert snapshot["status"] == "running" and snapshot["stage"] == "extract"
        assert snapshot["completed_chunks"] == 0 and snapshot["created_questions_count"] == 0
        assert set(snapshot) == {
            "job_id", "document_id", "status", "stage", "total_chunks", "completed_chunks",
            "rule_extracted_count", "llm_extracted_count", "created_questions_count",
            "failed_items_count", "skipped_duplicate_count", "has_canonical_text", "error_message",
        }
        assert client.get(f"/api/v1/import-jobs/{accepted['job_id']}").json() == snapshot

        release.set()
        final = wait_job(client, accepted["job_id"])

    assert final["status"] == "success"
    assert final["completed_chunks"] == final["total_chunks"] >= 1
    assert final["llm_extracted_count"] == final["created_questions_count"] == 2
    assert final["rule_extracted_count"] == 0


def test_rule_document_needs_no_model_and_reports_rule_counts(
    test_settings: Settings, db_engine: Engine,
) -> None:
    llm = ScriptedLLM(lambda *_: pytest.fail("rule path must not call the model"))
    bank_id = _bank(db_engine, test_settings)

    with open_client(test_settings, db_engine, llm) as client:
        _, job = upload_and_wait(client, bank_id, "rules.docx", make_docx(RULE_DOC.splitlines()))
        assets = client.get("/api/v1/assets/questions", params={"document_id": job["document_id"]}).json()

    assert llm.calls == []
    assert job["status"] == "success"
    assert (job["rule_extracted_count"], job["llm_extracted_count"]) == (4, 0)
    assert job["created_questions_count"] == 4 and job["failed_items_count"] == 0
    assert {item["extraction_source"] for item in assets["items"]} == {"rule"}
    assert all(item["import_job_id"] == job["job_id"] for item in assets["items"])


def test_default_service_without_api_key_imports_rule_items_and_reports_model_failures(
    test_settings: Settings, db_engine: Engine,
) -> None:
    bank_id = _bank(db_engine, test_settings)
    text = RULE_DOC.splitlines() + ["5. 缺少答案标记的题目"]

    # No dependency override: the real OpenAICompatibleClient is used, but with an empty key
    # it fails before any network I/O.
    with open_client(test_settings, db_engine, None) as client:
        _, job = upload_and_wait(client, bank_id, "nokey.docx", make_docx(text))
        failures = client.get(f"/api/v1/documents/{job['document_id']}/extraction-failures").json()

    assert job["status"] == "partial"
    assert job["rule_extracted_count"] == 4 and job["failed_items_count"] == 1
    assert "未配置模型密钥" in failures["items"][0]["reason"]
    assert failures["items"][0]["source_excerpt"].startswith("5.")


def test_duplicate_upload_is_409_while_running_and_after_completion(
    test_settings: Settings, db_engine: Engine,
) -> None:
    release = threading.Event()
    llm = ScriptedLLM(lambda text, _: (release.wait(10), judge_response(text))[1])
    bank_id = _bank(db_engine, test_settings)
    content = make_docx(["1. 去重题目"])

    with open_client(test_settings, db_engine, llm) as client:
        first = upload(client, bank_id, "a.docx", content)
        assert first.status_code == 202
        running = upload(client, bank_id, "copy-while-running.docx", content)
        assert running.status_code == 409
        assert _error(running)["code"] == "DUPLICATE_DOCUMENT"
        release.set()
        wait_job(client, first.json()["job_id"])
        finished = upload(client, bank_id, "copy-after.docx", content)
        assert finished.status_code == 409
        assert _error(finished)["detail"]["filename"] == "a.docx"

    assert _count(db_engine, Document) == 1 and _count(db_engine, ImportJob) == 1


@pytest.mark.parametrize(
    ("filename", "content", "code", "status"),
    [("notes.pdf", b"%PDF-1.4", "INVALID_FILE_TYPE", 400)],
)
def test_rejected_upload_creates_no_document_job_or_file(
    test_settings: Settings, db_engine: Engine, filename: str, content: bytes, code: str, status: int,
) -> None:
    bank_id = _bank(db_engine, test_settings)
    with open_client(test_settings, db_engine, ScriptedLLM()) as client:
        response = upload(client, bank_id, filename, content)
        missing_bank = upload(client, 9999, "x.docx", make_docx(["1. x"]))

    assert (response.status_code, _error(response)["code"]) == (status, code)
    assert (missing_bank.status_code, _error(missing_bank)["code"]) == (404, "BANK_NOT_FOUND")
    assert _count(db_engine, Document) == 0 and _count(db_engine, ImportJob) == 0
    assert list(test_settings.uploads_dir.glob("*")) == []


# ---------------------------------------------------------------------------
# Incremental persistence ("wash while storing")
# ---------------------------------------------------------------------------
def test_first_chunk_is_queryable_and_out_of_order_chunks_keep_source_order(
    test_settings: Settings, db_engine: Engine,
) -> None:
    """Chunk 1 is held back; chunks 2 and 3 land first and must be shifted when chunk 1 arrives."""
    release_first = threading.Event()

    def responder(text: str, _: str | None) -> str:
        if "Q-ONE" in text:
            release_first.wait(10)
        return judge_response(text)

    llm = ScriptedLLM(responder)
    bank_id = _bank(db_engine, test_settings)
    content = make_docx(["1. Q-ONE 题", "2. Q-TWO 题", "3. Q-THREE 题"])

    with open_client(
        test_settings, db_engine, llm, extraction_max_concurrency=3, **TINY_CHUNKS,
    ) as client:
        accepted = upload(client, bank_id, "order.docx", content).json()
        document_id = accepted["document_id"]

        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            status = client.get(f"/api/v1/import-jobs/{accepted['job_id']}").json()
            if status["completed_chunks"] == 2:
                break
            time.sleep(0.02)
        assert status["completed_chunks"] == 2 and status["total_chunks"] == 3
        assert status["status"] == "running" and status["created_questions_count"] == 2

        early = client.get("/api/v1/questions", params={"document_id": document_id, "limit": 50}).json()
        early_by_stem = {q["stem"]: q for q in early["items"]}
        assert set(early_by_stem) == {"Q-TWO 题", "Q-THREE 题"}, "committed chunks are visible mid-import"
        # A committed question can already be answered while the job is running.
        quiz = client.post(
            "/api/v1/answers",
            json={"question_id": early_by_stem["Q-TWO 题"]["id"], "user_answer": "true"},
        )
        assert quiz.status_code == 200, quiz.text

        release_first.set()
        final = wait_job(client, accepted["job_id"])
        late = client.get("/api/v1/questions", params={"document_id": document_id, "limit": 50}).json()

    assert final["status"] == "success" and final["completed_chunks"] == 3
    assert [q["stem"] for q in late["items"]] == ["Q-ONE 题", "Q-TWO 题", "Q-THREE 题"]
    assert [q["order_index"] for q in late["items"]] == [1, 2, 3]
    by_stem = {q["stem"]: q for q in late["items"]}
    for stem in ("Q-TWO 题", "Q-THREE 题"):
        assert by_stem[stem]["id"] == early_by_stem[stem]["id"], "primary keys stay stable when shifted"
    assert [q["question_no"] for q in late["items"]] == ["1", "2", "3"]


def test_llm_concurrency_is_limited_by_extraction_max_concurrency_setting(
    test_settings: Settings, db_engine: Engine,
) -> None:
    llm = ScriptedLLM(delay=0.05)
    bank_id = _bank(db_engine, test_settings)
    content = make_docx([f"{i}. 乱序题目{i}" for i in range(1, 9)])

    with open_client(
        test_settings, db_engine, llm, extraction_max_concurrency=2, extract_chunk_chars=12,
        extract_chunk_overlap=0,
    ) as client:
        _, job = upload_and_wait(client, bank_id, "conc.docx", content)

    assert job["total_chunks"] == 8 and job["created_questions_count"] == 8
    assert 2 <= llm.max_active <= 2


def test_user_writes_during_background_import_never_return_500(
    test_settings: Settings, db_engine: Engine,
) -> None:
    llm = ScriptedLLM(delay=0.01)
    bank_id = _bank(db_engine, test_settings)
    content = make_docx([f"{i}. 并发写入题目{i}" for i in range(1, 31)])
    failures: list[tuple[str, int]] = []
    attempts = 0

    with open_client(
        test_settings, db_engine, llm, extraction_max_concurrency=4, extract_chunk_chars=20,
        extract_chunk_overlap=0,
    ) as client:
        accepted = upload(client, bank_id, "writes.docx", content).json()
        stop = threading.Event()

        def hammer() -> None:
            nonlocal attempts
            while not stop.is_set():
                listing = client.get(
                    "/api/v1/questions", params={"document_id": accepted["document_id"], "limit": 100},
                ).json()
                if not listing.get("items"):
                    continue
                question_id = listing["items"][0]["id"]
                for label, response in (
                    ("patch", client.patch(f"/api/v1/questions/{question_id}", json={"analysis": "edited"})),
                    ("answer", client.post("/api/v1/answers", json={"question_id": question_id, "user_answer": "true"})),
                ):
                    attempts += 1
                    if response.status_code != 200:
                        failures.append((label, response.status_code))

        threads = [threading.Thread(target=hammer) for _ in range(3)]
        for thread in threads:
            thread.start()
        try:
            wait_job(client, accepted["job_id"], timeout=60)
        finally:
            stop.set()
            for thread in threads:
                thread.join()

    assert attempts > 0
    assert failures == [], f"{len(failures)}/{attempts} user writes failed during import: {failures[:3]}"


def test_concurrent_chunk_writes_and_api_reads_do_not_lock_or_reorder(
    test_settings: Settings, db_engine: Engine,
) -> None:
    llm = ScriptedLLM(delay=0.01)
    bank_id = _bank(db_engine, test_settings)
    total = 30
    content = make_docx([f"{i}. 并发写入题目{i}" for i in range(1, total + 1)])
    statuses: list[int] = []
    failures: list[tuple[str, int, str]] = []

    with open_client(
        test_settings, db_engine, llm, extraction_max_concurrency=4, extract_chunk_chars=20,
        extract_chunk_overlap=0,
    ) as client:
        accepted = upload(client, bank_id, "load.docx", content).json()
        stop = threading.Event()

        def hammer() -> None:
            while not stop.is_set():
                listing = client.get("/api/v1/questions", params={"document_id": accepted["document_id"], "limit": 100})
                polled = client.get(f"/api/v1/import-jobs/{accepted['job_id']}")
                responses = [("list", listing), ("job", polled)]
                for label, response in responses:
                    statuses.append(response.status_code)
                    if response.status_code != 200:
                        failures.append((label, response.status_code, response.text))

        threads = [threading.Thread(target=hammer) for _ in range(3)]
        for thread in threads:
            thread.start()
        try:
            job = wait_job(client, accepted["job_id"], timeout=60)
        finally:
            stop.set()
            for thread in threads:
                thread.join()
        questions = client.get(
            "/api/v1/questions", params={"document_id": accepted["document_id"], "limit": 100},
        ).json()["items"]

    assert statuses and not failures, failures[:3]
    assert job["status"] == "success" and job["created_questions_count"] == total
    assert [q["order_index"] for q in questions] == list(range(1, total + 1))
    assert [q["stem"] for q in questions] == [f"并发写入题目{i}" for i in range(1, total + 1)]


def test_duplicate_questions_inside_one_document_are_deduplicated_by_content_hash(
    test_settings: Settings, db_engine: Engine,
) -> None:
    bank_id = _bank(db_engine, test_settings)
    content = (FIXTURES / "duplicate_questions.docx").read_bytes()

    with open_client(test_settings, db_engine, ScriptedLLM()) as client:
        _, job = upload_and_wait(client, bank_id, "dup.docx", content)

    assert job["created_questions_count"] == 1
    with create_session_factory(db_engine)() as session:
        rows = session.scalars(select(Question)).all()
        assert len(rows) == 1
        assert rows[0].content_hash and len(rows[0].content_hash) == 64
        assert rows[0].extraction_source == "rule"
        assert rows[0].import_job_id == job["job_id"]
        clone = Question(
            document_id=rows[0].document_id, order_index=99, type=rows[0].type, stem=rows[0].stem,
            answer=rows[0].answer, analysis="", content_hash=rows[0].content_hash,
            review_status=rows[0].review_status,
        )
        session.add(clone)
        with pytest.raises(IntegrityError):
            session.flush()  # the unique (document_id, content_hash) index is the last line of defence
        session.rollback()


def test_oversized_numbered_question_reaches_model_once_in_full(
    test_settings: Settings, db_engine: Engine,
) -> None:
    """FR-04/05: preserve the entire numbered question, including its original tail."""
    llm = ScriptedLLM(lambda *_: json.dumps({
        "questions": [{"question_no": "1", "type": "judge", "stem": "超长题目同一题", "options": [],
                       "answer": "true", "analysis": ""}],
        "skipped": [],
    }, ensure_ascii=False))
    bank_id = _bank(db_engine, test_settings)
    content = make_docx(["1. 超长题目同一题" + "，很长的内容" * 12])

    with open_client(
        test_settings, db_engine, llm, extraction_max_concurrency=1, extract_chunk_chars=30,
        extract_chunk_overlap=10,
    ) as client:
        _, job = upload_and_wait(client, bank_id, "long.docx", content)

    assert job["total_chunks"] == 1
    assert [text for text, _ in llm.calls] == ["1. 超长题目同一题" + "，很长的内容" * 12]
    assert job["created_questions_count"] == 1
    assert _count(db_engine, Question) == 1


# ---------------------------------------------------------------------------
# Failure handling and convergence
# ---------------------------------------------------------------------------
def test_failed_items_keep_source_excerpt_and_can_be_retried_and_recovered(
    test_settings: Settings, db_engine: Engine,
) -> None:
    bad = json.dumps({"questions": [{"stem": "bad"}], "skipped": []})
    llm = ScriptedLLM(lambda *_: bad)
    bank_id = _bank(db_engine, test_settings)
    content = make_docx(["1. 第一道没有答案标记的题", "A. 甲", "B. 乙"])

    with open_client(test_settings, db_engine, llm) as client:
        _, job = upload_and_wait(client, bank_id, "fail.docx", content)
        document_id = job["document_id"]
        assert job["status"] == "failed" and job["created_questions_count"] == 0
        assert job["failed_items_count"] == 1 and job["error_message"]

        page = client.get(f"/api/v1/documents/{document_id}/extraction-failures").json()
        failure = page["items"][0]
        assert failure["source_excerpt"].startswith("1. 第一道没有答案标记的题")
        assert failure["source_excerpt"].count("\n") == 2  # original lines are preserved verbatim
        assert page["document"]["latest_import_job"]["job_id"] == job["job_id"]
        assert page["document"]["status"] == "failed"

        # Retry now that the model behaves: the question must be stored as an llm asset.
        llm._responder = lambda text, _: json.dumps({  # noqa: SLF001 - swap scripted behaviour
            "questions": [{"question_no": "1", "type": "single", "stem": "第一道没有答案标记的题",
                           "options": [{"key": "A", "text": "甲"}, {"key": "B", "text": "乙"}],
                           "answer": "A", "analysis": ""}],
            "skipped": [],
        }, ensure_ascii=False)
        retried = client.post(f"/api/v1/documents/{document_id}/extraction-failures/{failure['id']}/retry")
        assert retried.status_code == 200, retried.text
        assets = client.get("/api/v1/assets/questions", params={"document_id": document_id}).json()

    assert assets["total"] == 1
    assert assets["items"][0]["extraction_source"] == "llm"
    assert len(assets["items"][0]["content_hash"]) == 64


def test_manual_recovery_is_tagged_manual_and_rejects_duplicate_content(
    test_settings: Settings, db_engine: Engine,
) -> None:
    llm = ScriptedLLM(lambda *_: json.dumps({"questions": [], "skipped": [{"question_no": "2", "reason": "跳过"}]}))
    bank_id = _bank(db_engine, test_settings)
    content = make_docx(RULE_DOC.splitlines()[:6] + ["9. 模型跳过的题目"])
    payload = {
        "type": "single", "stem": "手工补录题", "analysis": "",
        "options": [{"key": "A", "text": "甲"}, {"key": "B", "text": "乙"}], "answer": "A",
    }

    with open_client(test_settings, db_engine, llm) as client:
        _, job = upload_and_wait(client, bank_id, "manual.docx", content)
        document_id = job["document_id"]
        failures = client.get(f"/api/v1/documents/{document_id}/extraction-failures").json()["items"]
        assert len(failures) == 1
        ok = client.post(f"/api/v1/documents/{document_id}/extraction-failures/{failures[0]['id']}/recover", json=payload)
        assert ok.status_code == 200, ok.text
        sources = {
            item["stem"]: item["extraction_source"]
            for item in client.get("/api/v1/assets/questions", params={"document_id": document_id}).json()["items"]
        }

    assert sources["手工补录题"] == "manual"
    assert [source for stem, source in sources.items() if stem.startswith("下列哪个是水果")] == ["rule"]


def test_corrupt_docx_converges_to_failed_not_stuck(test_settings: Settings, db_engine: Engine) -> None:
    bank_id = _bank(db_engine, test_settings)

    with open_client(test_settings, db_engine, ScriptedLLM()) as client:
        accepted, job = upload_and_wait(client, bank_id, "broken.docx", b"this is not a zip archive")
        documents = client.get(f"/api/v1/banks/{bank_id}/documents").json()["items"]

    assert job["status"] == "failed" and job["stage"] == "finished"
    assert job["error_message"]
    assert documents[0]["status"] == "failed"
    assert documents[0]["latest_import_job"]["job_id"] == accepted["job_id"]
    assert _count(db_engine, Question) == 0


def test_pipeline_crash_after_first_chunk_converges_to_partial_and_keeps_committed_chunk(
    test_settings: Settings, db_engine: Engine, monkeypatch: pytest.MonkeyPatch,
) -> None:
    real_commit = import_jobs_module.SQLiteAssetSink.commit_chunk
    calls = {"n": 0}

    def crashing_commit(self: Any, result: Any) -> None:
        calls["n"] += 1
        if calls["n"] == 2:
            raise RuntimeError("simulated storage crash")
        real_commit(self, result)

    monkeypatch.setattr(import_jobs_module.SQLiteAssetSink, "commit_chunk", crashing_commit)
    bank_id = _bank(db_engine, test_settings)
    content = make_docx(["1. Q-ONE 题", "2. Q-TWO 题"])

    with open_client(
        test_settings, db_engine, ScriptedLLM(), extraction_max_concurrency=1, **TINY_CHUNKS,
    ) as client:
        _, job = upload_and_wait(client, bank_id, "crash.docx", content)
        documents = client.get(f"/api/v1/banks/{bank_id}/documents").json()["items"]

    assert job["status"] == "partial" and job["stage"] == "finished"
    assert job["created_questions_count"] == 1 and job["error_message"]
    assert "simulated" not in job["error_message"], "internal exception text must not leak to clients"
    assert documents[0]["status"] == "partial" and documents[0]["question_count"] == 1


def test_total_pipeline_failure_without_output_converges_to_failed(
    test_settings: Settings, db_engine: Engine, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from quizforge.pipeline.runner import CleaningPipeline

    async def boom(self: Any, path: Path) -> None:
        raise RuntimeError("unexpected")

    monkeypatch.setattr(CleaningPipeline, "run", boom)
    bank_id = _bank(db_engine, test_settings)

    with open_client(test_settings, db_engine, ScriptedLLM()) as client:
        _, job = upload_and_wait(client, bank_id, "x.docx", make_docx(["1. x"]))

    assert job["status"] == "failed" and job["stage"] == "finished" and job["error_message"]


# ---------------------------------------------------------------------------
# Lifecycle: task references, graceful shutdown, restart recovery
# ---------------------------------------------------------------------------
def test_background_task_reference_survives_gc_and_is_released_when_done(
    test_settings: Settings, db_engine: Engine,
) -> None:
    release = threading.Event()
    llm = ScriptedLLM(lambda text, _: (release.wait(10), judge_response(text))[1])
    bank_id = _bank(db_engine, test_settings)

    with open_client(test_settings, db_engine, llm) as client:
        manager = client.app.state.import_manager  # type: ignore[attr-defined]
        accepted = upload(client, bank_id, "gc.docx", make_docx(["1. 垃圾回收题"])).json()
        assert len(manager.tasks) == 1
        gc.collect()
        assert len(manager.tasks) == 1
        release.set()
        job = wait_job(client, accepted["job_id"])
        deadline = time.monotonic() + 2
        while manager.tasks and time.monotonic() < deadline:
            time.sleep(0.01)

    assert job["status"] == "success"
    assert len(manager.tasks) == 0


def test_graceful_shutdown_waits_for_running_import_then_persists_terminal_state(
    test_settings: Settings, db_engine: Engine,
) -> None:
    release = threading.Event()
    llm = ScriptedLLM(lambda text, _: (release.wait(10), judge_response(text))[1])
    bank_id = _bank(db_engine, test_settings)
    timer = threading.Timer(0.4, release.set)

    with open_client(test_settings, db_engine, llm) as client:
        accepted = upload(client, bank_id, "shutdown.docx", make_docx(["1. 关闭时仍在导入"])).json()
        time.sleep(0.1)
        timer.start()
    timer.join()

    with create_session_factory(db_engine)() as session:
        job = session.get(ImportJob, accepted["job_id"])
        assert job is not None
        assert (job.status, job.stage) == ("success", "finished")
        assert session.scalar(select(func.count()).select_from(Question)) == 1


def _seed_document(engine: Engine, settings: Settings, *, file_bytes: bytes | None, status: str,
                   created: int = 0) -> tuple[int, str]:
    uploads = settings.data_dir / "uploads"
    uploads.mkdir(parents=True, exist_ok=True)
    job_id = str(uuid4())
    with create_session_factory(engine)() as session:
        bank_id = BankService(session, settings).create_bank(f"seed-{job_id[:6]}").id
        document = Document(
            bank_id=bank_id, filename="seed.docx", file_hash=job_id.replace("-", "").ljust(64, "0"),
            file_path=f"uploads/seed_{job_id[:6]}.docx",
        )
        session.add(document)
        session.flush()
        if file_bytes is not None:
            (settings.data_dir / document.file_path).write_bytes(file_bytes)
        session.add(ImportJob(
            job_id=job_id, document_id=document.id, status=status, created_questions_count=created,
        ))
        session.commit()
        return document.id, job_id


def test_restart_reschedules_queued_jobs_and_closes_interrupted_running_jobs(
    test_settings: Settings, db_engine: Engine,
) -> None:
    _, queued_id = _seed_document(
        db_engine, test_settings, file_bytes=make_docx(RULE_DOC.splitlines()), status="queued",
    )
    _, running_empty_id = _seed_document(db_engine, test_settings, file_bytes=None, status="running")
    running_doc, running_partial_id = _seed_document(
        db_engine, test_settings, file_bytes=None, status="running", created=2,
    )
    _, missing_file_id = _seed_document(db_engine, test_settings, file_bytes=None, status="queued")

    with open_client(test_settings, db_engine, None) as client:
        queued = wait_job(client, queued_id)
        interrupted = wait_job(client, running_empty_id)
        partial = wait_job(client, running_partial_id)
        missing = wait_job(client, missing_file_id)

    assert queued["status"] == "success" and queued["rule_extracted_count"] == 4
    assert interrupted["status"] == "failed" and "服务意外中断" in interrupted["error_message"]
    assert partial["status"] == "partial" and "服务意外中断" in partial["error_message"]
    assert missing["status"] == "failed", "queued job whose upload vanished must not stay queued"
    with create_session_factory(db_engine)() as session:
        assert session.get(Document, running_doc).status.value == "partial"  # type: ignore[union-attr]


# ---------------------------------------------------------------------------
# Query edges
# ---------------------------------------------------------------------------
def test_unknown_job_and_historical_document_return_404_and_null_job(
    test_settings: Settings, db_engine: Engine,
) -> None:
    with create_session_factory(db_engine)() as session:
        bank_id = BankService(session, test_settings).create_bank("历史").id
        session.add(Document(bank_id=bank_id, filename="old.docx", file_hash="f" * 64, file_path="uploads/1_old.docx"))
        session.commit()
        document_id = session.scalar(select(Document.id))

    with open_client(test_settings, db_engine, None) as client:
        unknown = client.get("/api/v1/import-jobs/does-not-exist")
        historical = client.get(f"/api/v1/documents/{document_id}/import-status")
        missing_document = client.get("/api/v1/documents/9999/import-status")
        listing = client.get(f"/api/v1/banks/{bank_id}/documents").json()

    for response in (unknown, historical, missing_document):
        assert response.status_code == 404
        assert _error(response)["code"] == "IMPORT_JOB_NOT_FOUND"
    assert listing["items"][0]["latest_import_job"] is None


def test_deleting_a_document_removes_jobs_and_questions(
    test_settings: Settings, db_engine: Engine,
) -> None:
    bank_id = _bank(db_engine, test_settings)
    with open_client(test_settings, db_engine, ScriptedLLM()) as client:
        _, job = upload_and_wait(client, bank_id, "del.docx", make_docx(RULE_DOC.splitlines()))
        deleted = client.delete(f"/api/v1/documents/{job['document_id']}")
        after = client.get(f"/api/v1/import-jobs/{job['job_id']}")

    assert deleted.status_code == 200 and deleted.json()["deleted_questions"] == 4
    assert after.status_code == 404
    assert _count(db_engine, ImportJob) == 0 and _count(db_engine, Question) == 0
    assert _count(db_engine, ExtractionFailureRecord) == 0


def test_deleting_a_document_mid_import_does_not_crash_or_resurrect_rows(
    test_settings: Settings, db_engine: Engine,
) -> None:
    release = threading.Event()
    llm = ScriptedLLM(lambda text, _: (release.wait(10), judge_response(text))[1])
    bank_id = _bank(db_engine, test_settings)

    with open_client(test_settings, db_engine, llm) as client:
        accepted = upload(client, bank_id, "mid.docx", make_docx(["1. 导入中被删除"])).json()
        deadline = time.monotonic() + 5
        while client.get(f"/api/v1/import-jobs/{accepted['job_id']}").json()["stage"] != "extract":
            assert time.monotonic() < deadline
            time.sleep(0.02)
        assert client.delete(f"/api/v1/documents/{accepted['document_id']}").status_code == 200
        release.set()
        time.sleep(0.3)
        health = client.get("/health")

    assert health.status_code == 200
    assert _count(db_engine, Document) == 0
    assert _count(db_engine, ImportJob) == 0
    assert _count(db_engine, Question) == 0


_: Callable[..., Any] | None = None
