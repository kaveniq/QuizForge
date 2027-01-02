"""Independent QA tests for `ExtractionService` (T-07, FR-02–FR-05)."""

from __future__ import annotations

import json
import time
from hashlib import sha256
from pathlib import Path

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from quizforge.config import Settings
from quizforge.domain.enums import DocumentStatus, QuestionType, ReviewStatus
from quizforge.errors import ErrorCode, QuizForgeError
from quizforge.persistence.models import Document, ExtractionFailureRecord, Question
from quizforge.persistence.repositories import DocumentRepository
from quizforge.services.bank_service import BankService
from quizforge.services.extraction_service import ExtractionService
from tests.conftest import DEFAULT_EXTRACTION, FakeLLMClient
from tests.helpers import make_docx

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
BACKUP_PREFIX = "quizforge-"


def _count(session: Session, model: type) -> int:
    return session.scalar(select(func.count()).select_from(model)) or 0


def _service(session: Session, settings: Settings, llm: FakeLLMClient) -> ExtractionService:
    return ExtractionService(session, settings, llm_client=llm)


def _docx_bytes(name: str = "simple_10_single.docx") -> bytes:
    return (FIXTURES / name).read_bytes()


def _bank_id(session: Session, settings: Settings, name: str = "题库A") -> int:
    return BankService(session, settings).create_bank(name).id


# ---------------------------------------------------------------------------
# T-S03: global duplicate file_hash across banks
# ---------------------------------------------------------------------------
def test_duplicate_file_hash_across_banks(
    db_session: Session, test_settings: Settings, fake_llm_client: FakeLLMClient
) -> None:
    service = _service(db_session, test_settings, fake_llm_client)
    bank_a = _bank_id(db_session, test_settings, "银行A")
    bank_b = _bank_id(db_session, test_settings, "银行B")
    content = _docx_bytes()
    first = service.import_document(bank_a, "original.docx", content)
    questions_after_first = _count(db_session, Question)

    with pytest.raises(QuizForgeError) as exc:
        service.import_document(bank_b, "renamed_copy.docx", content)

    error = exc.value
    assert error.code == ErrorCode.DUPLICATE_DOCUMENT
    detail = error.detail
    assert isinstance(detail, dict)
    assert detail["bank_name"] == "银行A"
    assert detail["filename"] == "original.docx"
    assert isinstance(detail["imported_at"], str) and detail["imported_at"].endswith("Z")
    assert _count(db_session, Question) == questions_after_first
    assert first.document.question_count == questions_after_first


# ---------------------------------------------------------------------------
# T-S04: zero valid questions → failed document + EXTRACTION_FAILED
# ---------------------------------------------------------------------------
def test_zero_valid_questions_commits_failed_and_raises(
    db_session: Session, test_settings: Settings, fake_llm_client: FakeLLMClient
) -> None:
    invalid_batch = json.dumps(
        {
            "questions": [{"question_no": "1", "type": "single", "stem": "无选项题干"}],
            "skipped": [],
        },
        ensure_ascii=False,
    )
    # Exhaust default LLM retries without falling through to DEFAULT_EXTRACTION.
    fake_llm_client.responses.extend([invalid_batch, invalid_batch])
    service = _service(db_session, test_settings, fake_llm_client)
    bank_id = _bank_id(db_session, test_settings)

    with pytest.raises(QuizForgeError) as exc:
        service.import_document(bank_id, "empty.docx", _docx_bytes())

    assert exc.value.code == ErrorCode.EXTRACTION_FAILED
    detail = exc.value.detail
    assert isinstance(detail, dict)
    document_id = detail["document_id"]
    assert detail["status"] == DocumentStatus.FAILED.value
    assert isinstance(detail["report"], list) and detail["report"]

    db_session.expire_all()
    document = DocumentRepository(db_session).get(document_id)
    assert document is not None
    assert document.status == DocumentStatus.FAILED
    assert document.question_count == 0
    assert _count(db_session, Question) == 0


# ---------------------------------------------------------------------------
# T-S05: partial extraction (valid + skipped / invalid)
# ---------------------------------------------------------------------------
def test_partial_extraction_stores_valid_only_and_reports_failures(
    db_session: Session, test_settings: Settings, fake_llm_client: FakeLLMClient
) -> None:
    service = _service(db_session, test_settings, fake_llm_client)
    bank_id = _bank_id(db_session, test_settings)
    # DEFAULT_EXTRACTION: 2 valid + 1 skipped
    result = service.import_document(bank_id, "mixed.docx", _docx_bytes("mixed_types.docx"))

    assert result.document.status == DocumentStatus.PARTIAL
    assert result.document.question_count == 2
    assert result.document.failed_count >= 1
    assert any("简答题" in item.reason or item.reason for item in result.report)

    db_session.expire_all()
    stored = DocumentRepository(db_session).get(result.document.id)
    assert stored is not None and stored.status == DocumentStatus.PARTIAL
    assert stored.extraction_report
    questions = db_session.scalars(
        select(Question).where(Question.document_id == result.document.id).order_by(Question.order_index)
    ).all()
    assert len(questions) == 2


# ---------------------------------------------------------------------------
# T-S06: full success — order_index, question_no, excerpt, unverified answer
# ---------------------------------------------------------------------------
def test_full_success_contiguous_order_and_metadata(
    db_session: Session, test_settings: Settings, fake_llm_client: FakeLLMClient
) -> None:
    only_valid = json.dumps(
        {
            "questions": [
                {
                    "question_no": "1",
                    "type": QuestionType.SINGLE,
                    "stem": "2 + 2 等于多少？",
                    "options": [{"key": "A", "text": "4"}, {"key": "B", "text": "5"}],
                    "answer": "A",
                    "analysis": "",
                },
                {
                    "question_no": "2",
                    "type": QuestionType.JUDGE,
                    "stem": "地球绕太阳运行。",
                    "options": [],
                    "answer": "",
                    "analysis": "",
                },
            ],
            "skipped": [],
        },
        ensure_ascii=False,
    )
    fake_llm_client.responses.append(only_valid)
    service = _service(db_session, test_settings, fake_llm_client)
    bank_id = _bank_id(db_session, test_settings)
    result = service.import_document(bank_id, "quiz.docx", _docx_bytes())

    assert result.document.status == DocumentStatus.SUCCESS
    assert result.document.failed_count == 0

    questions = db_session.scalars(
        select(Question).where(Question.document_id == result.document.id).order_by(Question.order_index)
    ).all()
    assert [question.order_index for question in questions] == list(range(1, len(questions) + 1))
    assert questions[0].question_no == "1"
    assert questions[0].source_excerpt.strip()
    assert questions[1].answer == ""
    assert questions[1].review_status == ReviewStatus.UNVERIFIED


def test_simple_ten_fixture_success_order(
    db_session: Session, test_settings: Settings, fake_llm_client: FakeLLMClient
) -> None:
    """Ten valid singles from fixture-driven parse + default LLM batch."""
    batch = {
        "questions": [
            {
                "question_no": str(index),
                "type": QuestionType.SINGLE,
                "stem": f"题干{index}",
                "options": [{"key": "A", "text": "对"}, {"key": "B", "text": "错"}],
                "answer": "A",
                "analysis": "",
            }
            for index in range(1, 11)
        ],
        "skipped": [],
    }
    fake_llm_client.responses.append(json.dumps(batch, ensure_ascii=False))
    service = _service(db_session, test_settings, fake_llm_client)
    bank_id = _bank_id(db_session, test_settings)
    result = service.import_document(bank_id, "ten.docx", _docx_bytes())
    assert result.document.status == DocumentStatus.SUCCESS
    assert result.document.question_count == 10
    order_indexes = db_session.scalars(
        select(Question.order_index)
        .where(Question.document_id == result.document.id)
        .order_by(Question.order_index)
    ).all()
    assert order_indexes == list(range(1, 11))


# ---------------------------------------------------------------------------
# Retry: invalid JSON then validation_error path succeeds
# ---------------------------------------------------------------------------
def test_llm_retry_invalid_json_then_valid(
    db_session: Session, test_settings: Settings, fake_llm_client: FakeLLMClient
) -> None:
    fake_llm_client.responses.extend(["not-json", DEFAULT_EXTRACTION])
    service = _service(db_session, test_settings, fake_llm_client)
    bank_id = _bank_id(db_session, test_settings)
    result = service.import_document(bank_id, "retry.docx", _docx_bytes())

    assert result.document.question_count == 2
    assert len(fake_llm_client.calls) >= 2
    assert fake_llm_client.calls[1][1] is not None


# ---------------------------------------------------------------------------
# Dual-track rollback on upstream LLM errors
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("code", [ErrorCode.LLM_TIMEOUT, ErrorCode.LLM_UPSTREAM_ERROR])
def test_llm_failure_rolls_back_document_and_upload_file(
    db_session: Session,
    test_settings: Settings,
    fake_llm_client: FakeLLMClient,
    code: ErrorCode,
) -> None:
    fake_llm_client.responses.append(QuizForgeError(code, "upstream"))
    service = _service(db_session, test_settings, fake_llm_client)
    bank_id = _bank_id(db_session, test_settings)
    content = _docx_bytes()
    file_hash = sha256(content).hexdigest()
    uploads = test_settings.uploads_dir

    with pytest.raises(QuizForgeError) as exc:
        service.import_document(bank_id, "rollback.docx", content)

    assert exc.value.code == code
    assert _count(db_session, Document) == 0
    assert list(uploads.glob("*")) == []

    fake_llm_client.responses.append(DEFAULT_EXTRACTION)
    recovered = service.import_document(bank_id, "rollback.docx", content)
    assert recovered.document.question_count > 0
    assert DocumentRepository(db_session).get_by_hash(file_hash) is not None


# ---------------------------------------------------------------------------
# Dedupe, filename sanitization, backup, list, delete
# ---------------------------------------------------------------------------
def test_duplicate_content_counted_separately_from_failures(
    db_session: Session, test_settings: Settings, fake_llm_client: FakeLLMClient
) -> None:
    duplicate_stem = "下列哪个是水果？"
    payload = json.dumps(
        {
            "questions": [
                {
                    "question_no": "1",
                    "type": QuestionType.SINGLE,
                    "stem": duplicate_stem,
                    "options": [{"key": "A", "text": "苹果"}, {"key": "B", "text": "汽车"}],
                    "answer": "A",
                    "analysis": "",
                },
                {
                    "question_no": "2",
                    "type": QuestionType.SINGLE,
                    "stem": duplicate_stem,
                    "options": [{"key": "A", "text": "香蕉"}, {"key": "B", "text": "石头"}],
                    "answer": "A",
                    "analysis": "",
                },
            ],
            "skipped": [],
        },
        ensure_ascii=False,
    )
    fake_llm_client.responses.append(payload)
    service = _service(db_session, test_settings, fake_llm_client)
    bank_id = _bank_id(db_session, test_settings)
    result = service.import_document(bank_id, "dup.docx", _docx_bytes("duplicate_questions.docx"))

    assert result.document.question_count == 1
    assert result.document.skipped_duplicate_count == 1
    assert result.document.failed_count == 0 and result.report == []
    assert _count(db_session, ExtractionFailureRecord) == 0


def test_sync_import_sends_whole_questions_without_overlap(
    db_session: Session, test_settings: Settings, fake_llm_client: FakeLLMClient,
) -> None:
    settings = test_settings.model_copy(update={"extract_chunk_chars": 24, "extract_chunk_overlap": 5})
    service = _service(db_session, settings, fake_llm_client)
    questions = [f"{i}. 单独核对这里的每一道完整题目{i}。" for i in range(1, 4)]
    service.import_document(_bank_id(db_session, settings), "atomic.docx", make_docx(questions))
    assert [text.strip() for text, _ in fake_llm_client.calls] == questions


def test_malicious_filename_sanitized(
    db_session: Session, test_settings: Settings, fake_llm_client: FakeLLMClient
) -> None:
    service = _service(db_session, test_settings, fake_llm_client)
    bank_id = _bank_id(db_session, test_settings)
    result = service.import_document(bank_id, "../../evil.docx", _docx_bytes())

    assert result.document.filename == "evil.docx"
    assert ".." not in result.document.filename


def test_successful_import_creates_sqlite_backup(
    db_session: Session, test_settings: Settings, fake_llm_client: FakeLLMClient
) -> None:
    backups_dir = test_settings.backups_dir
    backups_dir.mkdir(parents=True, exist_ok=True)
    before = {path.name for path in backups_dir.glob(f"{BACKUP_PREFIX}*.db")}

    service = _service(db_session, test_settings, fake_llm_client)
    bank_id = _bank_id(db_session, test_settings)
    service.import_document(bank_id, "backup.docx", _docx_bytes())

    after = {path.name for path in backups_dir.glob(f"{BACKUP_PREFIX}*.db")}
    assert len(after) == len(before) + 1
    assert len(after) <= 10


def test_list_documents_created_at_desc_and_missing_bank(
    db_session: Session, test_settings: Settings, fake_llm_client: FakeLLMClient
) -> None:
    service = _service(db_session, test_settings, fake_llm_client)
    bank_id = _bank_id(db_session, test_settings)
    first = service.import_document(bank_id, "first.docx", _docx_bytes())
    time.sleep(0.01)
    second = service.import_document(bank_id, "second.docx", _docx_bytes("mixed_types.docx"))

    listing = service.list_documents(bank_id)
    assert listing.total == 2
    assert listing.items[0].id == second.document.id
    assert listing.items[1].id == first.document.id

    with pytest.raises(QuizForgeError) as exc:
        service.list_documents(9_999)
    assert exc.value.code == ErrorCode.BANK_NOT_FOUND


def test_delete_document_cascades_questions_and_removes_file(
    db_session: Session, test_settings: Settings, fake_llm_client: FakeLLMClient
) -> None:
    service = _service(db_session, test_settings, fake_llm_client)
    bank_id = _bank_id(db_session, test_settings)
    imported = service.import_document(bank_id, "remove.docx", _docx_bytes())
    document = DocumentRepository(db_session).get(imported.document.id)
    assert document is not None
    upload_path = test_settings.uploads_dir / Path(document.file_path).name
    assert upload_path.is_file()

    deleted = service.delete_document(imported.document.id)
    assert deleted.deleted is True
    assert deleted.deleted_questions == imported.document.question_count
    assert DocumentRepository(db_session).get(imported.document.id) is None
    assert _count(db_session, Question) == 0
    assert not upload_path.exists()

    with pytest.raises(QuizForgeError) as exc:
        service.delete_document(imported.document.id)
    assert exc.value.code == ErrorCode.DOCUMENT_NOT_FOUND
