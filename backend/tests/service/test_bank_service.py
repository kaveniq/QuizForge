"""Independent QA tests for `BankService` (T-04, FR-01).

These tests are adversarial against the contract in:
- docs/01-requirements.md  (FR-01)
- docs/03-data-model.md    (§2, §7)
- docs/05-api-contract.md  (§2)
- docs/07-testing.md       (§3.4: T-S01, T-S02)
"""

from __future__ import annotations

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from quizforge.config import Settings
from quizforge.domain.enums import QuestionType
from quizforge.errors import ErrorCode, QuizForgeError
from quizforge.persistence.models import AnswerRecord, Bank, Document, IssueFlag, Question
from quizforge.persistence.repositories import (
    AnswerRecordRepository,
    BankRepository,
    DocumentRepository,
    IssueFlagRepository,
    QuestionRepository,
)
from quizforge.services.bank_service import BankService


def _count(session: Session, model: type) -> int:
    return session.scalar(select(func.count()).select_from(model)) or 0


def _service(session: Session, settings: Settings) -> BankService:
    return BankService(session, settings)


# ---------------------------------------------------------------------------
# T-S01: duplicate bank name — case-insensitive and whitespace-trimmed
# ---------------------------------------------------------------------------
def test_create_bank_duplicate_name_case_insensitive_and_trimmed(
    db_session: Session, test_settings: Settings
) -> None:
    service = _service(db_session, test_settings)
    service.create_bank("CS101")

    for duplicate in ("cs101", "CS101", "  CS101  ", "Cs101"):
        with pytest.raises(QuizForgeError) as exc:
            service.create_bank(duplicate)
        assert exc.value.code == ErrorCode.DUPLICATE_BANK_NAME


def test_create_bank_name_length_boundaries(db_session: Session, test_settings: Settings) -> None:
    service = _service(db_session, test_settings)

    for invalid in ("", "   "):
        with pytest.raises(QuizForgeError) as exc:
            service.create_bank(invalid)
        assert exc.value.code == ErrorCode.INVALID_INPUT

    assert service.create_bank("x" * 50).name == "x" * 50

    with pytest.raises(QuizForgeError) as exc:
        service.create_bank("y" * 51)
    assert exc.value.code == ErrorCode.INVALID_INPUT


def test_create_bank_trims_surrounding_whitespace(
    db_session: Session, test_settings: Settings
) -> None:
    service = _service(db_session, test_settings)
    created = service.create_bank("  高等数学  ")
    assert created.name == "高等数学"


def test_create_bank_db_unique_constraint_is_case_insensitive(
    db_session: Session, test_settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Bypass the service pre-check to prove the DB-level NOCASE UNIQUE holds."""
    service = _service(db_session, test_settings)
    service.create_bank("CS101")

    monkeypatch.setattr(BankRepository, "get_by_name", lambda self, name: None)
    with pytest.raises(QuizForgeError) as exc:
        service.create_bank("cs101")
    assert exc.value.code == ErrorCode.DUPLICATE_BANK_NAME
    # rollback must not leave partial rows
    assert _count(db_session, Bank) == 1


# ---------------------------------------------------------------------------
# Rename
# ---------------------------------------------------------------------------
def test_rename_bank_updates_name_and_preserves_children(
    db_session: Session, test_settings: Settings
) -> None:
    service = _service(db_session, test_settings)
    created = service.create_bank("计算机网络")

    document = DocumentRepository(db_session).create(
        Document(bank_id=created.id, filename="a.docx", file_hash="1" * 64, file_path="uploads/a.docx")
    )
    QuestionRepository(db_session).create(
        Question(document_id=document.id, order_index=1, type=QuestionType.SINGLE, stem="题干")
    )
    db_session.commit()

    renamed = service.rename_bank(created.id, "计算机网络（第2版）")

    assert renamed.id == created.id
    assert renamed.name == "计算机网络（第2版）"
    assert renamed.updated_at > created.updated_at
    assert DocumentRepository(db_session).list(created.id)[1] == 1
    assert QuestionRepository(db_session).list(bank_id=created.id)[1] == 1


def test_rename_bank_to_own_name_different_case_succeeds(
    db_session: Session, test_settings: Settings
) -> None:
    service = _service(db_session, test_settings)
    created = service.create_bank("CS101")

    renamed = service.rename_bank(created.id, "cs101")

    assert renamed.id == created.id
    assert renamed.name == "cs101"


def test_rename_bank_to_other_bank_name_is_duplicate(
    db_session: Session, test_settings: Settings
) -> None:
    service = _service(db_session, test_settings)
    first = service.create_bank("Math101")
    service.create_bank("CS101")

    with pytest.raises(QuizForgeError) as exc:
        service.rename_bank(first.id, "cs101")
    assert exc.value.code == ErrorCode.DUPLICATE_BANK_NAME


def test_rename_bank_db_unique_constraint_fallback(
    db_session: Session, test_settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    service = _service(db_session, test_settings)
    first = service.create_bank("Math101")
    service.create_bank("CS101")

    monkeypatch.setattr(BankRepository, "get_by_name", lambda self, name: None)
    with pytest.raises(QuizForgeError) as exc:
        service.rename_bank(first.id, "CS101")
    assert exc.value.code == ErrorCode.DUPLICATE_BANK_NAME
    assert _count(db_session, Bank) == 2


def test_rename_nonexistent_bank_raises_not_found(
    db_session: Session, test_settings: Settings
) -> None:
    service = _service(db_session, test_settings)
    with pytest.raises(QuizForgeError) as exc:
        service.rename_bank(999, "新名字")
    assert exc.value.code == ErrorCode.BANK_NOT_FOUND


# ---------------------------------------------------------------------------
# List: ordering, counts, pagination
# ---------------------------------------------------------------------------
def test_list_banks_orders_by_created_at_desc_with_counts_and_pagination(
    db_session: Session, test_settings: Settings
) -> None:
    service = _service(db_session, test_settings)
    first = service.create_bank("第一门课")
    second = service.create_bank("第二门课")
    third = service.create_bank("第三门课")

    doc1 = DocumentRepository(db_session).create(
        Document(bank_id=first.id, filename="a.docx", file_hash="1" * 64, file_path="uploads/a.docx")
    )
    QuestionRepository(db_session).create_many(
        [
            Question(document_id=doc1.id, order_index=1, type=QuestionType.SINGLE, stem="1"),
            Question(document_id=doc1.id, order_index=2, type=QuestionType.SINGLE, stem="2"),
        ]
    )
    doc2 = DocumentRepository(db_session).create(
        Document(bank_id=second.id, filename="b.docx", file_hash="2" * 64, file_path="uploads/b.docx")
    )
    QuestionRepository(db_session).create(
        Question(document_id=doc2.id, order_index=1, type=QuestionType.JUDGE, stem="3")
    )
    db_session.commit()

    page = service.list_banks(skip=0, limit=20)
    assert page.total == 3
    assert page.skip == 0
    assert page.limit == 20
    assert [bank.name for bank in page.items] == ["第三门课", "第二门课", "第一门课"]

    by_name = {bank.name: bank for bank in page.items}
    assert (by_name["第一门课"].document_count, by_name["第一门课"].question_count) == (1, 2)
    assert (by_name["第二门课"].document_count, by_name["第二门课"].question_count) == (1, 1)
    assert (by_name["第三门课"].document_count, by_name["第三门课"].question_count) == (0, 0)

    paged = service.list_banks(skip=1, limit=1)
    assert paged.total == 3
    assert paged.skip == 1
    assert paged.limit == 1
    assert [bank.name for bank in paged.items] == ["第二门课"]


# ---------------------------------------------------------------------------
# T-S02: delete cascades documents/questions/records/issues AND upload files
# ---------------------------------------------------------------------------
def test_delete_bank_cascades_all_children_and_cleans_upload_files(
    db_session: Session, test_settings: Settings
) -> None:
    service = _service(db_session, test_settings)
    created = service.create_bank("计算机网络")
    bank_id = created.id

    document_repo = DocumentRepository(db_session)
    question_repo = QuestionRepository(db_session)
    record_repo = AnswerRecordRepository(db_session)
    issue_repo = IssueFlagRepository(db_session)

    doc1 = document_repo.create(
        Document(bank_id=bank_id, filename="a.docx", file_hash="1" * 64, file_path="uploads/a.docx")
    )
    doc2 = document_repo.create(
        Document(bank_id=bank_id, filename="b.docx", file_hash="2" * 64, file_path="uploads/b.docx")
    )

    q1 = question_repo.create(
        Question(document_id=doc1.id, order_index=1, type=QuestionType.SINGLE, stem="Q1")
    )
    q2 = question_repo.create(
        Question(document_id=doc1.id, order_index=2, type=QuestionType.SINGLE, stem="Q2")
    )
    q3 = question_repo.create(
        Question(document_id=doc2.id, order_index=1, type=QuestionType.JUDGE, stem="Q3")
    )

    record_repo.create(AnswerRecord(question_id=q1.id, is_correct=True))
    record_repo.create(AnswerRecord(question_id=q3.id, is_correct=False))
    record_repo.create(AnswerRecord(question_id=q3.id, is_correct=False))

    issue_repo.create(IssueFlag(question_id=q1.id, note="备注1"))
    issue_repo.create(IssueFlag(question_id=q2.id, note="备注2"))

    upload_a = test_settings.uploads_dir / "a.docx"
    upload_b = test_settings.uploads_dir / "b.docx"
    upload_a.write_text("content-a", encoding="utf-8")
    upload_b.write_text("content-b", encoding="utf-8")
    db_session.commit()

    result = service.delete_bank(bank_id)

    assert result.deleted is True
    assert result.deleted_documents == 2
    assert result.deleted_questions == 3
    assert result.deleted_records == 3
    assert result.deleted_issues == 2

    # no orphans anywhere
    assert _count(db_session, Bank) == 0
    assert _count(db_session, Document) == 0
    assert _count(db_session, Question) == 0
    assert _count(db_session, AnswerRecord) == 0
    assert _count(db_session, IssueFlag) == 0

    # files removed synchronously after commit
    assert not upload_a.exists()
    assert not upload_b.exists()


def test_delete_bank_missing_upload_file_does_not_break_db_delete(
    db_session: Session, test_settings: Settings
) -> None:
    service = _service(db_session, test_settings)
    created = service.create_bank("计算机网络")

    document = DocumentRepository(db_session).create(
        Document(
            bank_id=created.id, filename="ghost.docx", file_hash="1" * 64, file_path="uploads/ghost.docx"
        )
    )
    QuestionRepository(db_session).create(
        Question(document_id=document.id, order_index=1, type=QuestionType.JUDGE, stem="Q")
    )
    db_session.commit()
    # no file is created on disk for ghost.docx

    result = service.delete_bank(created.id)

    assert result.deleted_documents == 1
    assert result.deleted_questions == 1
    assert _count(db_session, Bank) == 0
    assert _count(db_session, Question) == 0


def test_delete_bank_ignores_illegal_upload_path(
    db_session: Session, test_settings: Settings
) -> None:
    service = _service(db_session, test_settings)
    created = service.create_bank("计算机网络")

    DocumentRepository(db_session).create(
        Document(
            bank_id=created.id, filename="evil.docx", file_hash="1" * 64, file_path="../evil.docx"
        )
    )
    db_session.commit()

    result = service.delete_bank(created.id)

    assert result.deleted_documents == 1
    assert _count(db_session, Document) == 0


def test_delete_nonexistent_bank_raises_not_found(
    db_session: Session, test_settings: Settings
) -> None:
    service = _service(db_session, test_settings)
    with pytest.raises(QuizForgeError) as exc:
        service.delete_bank(999)
    assert exc.value.code == ErrorCode.BANK_NOT_FOUND
