"""Independent QA tests for IssueService (T-05, FR-09 / NFR-02).

These tests exercise the service layer directly against a temporary SQLite
database provided by ``tests/conftest.py``. They verify the contract in
``docs/05-api-contract.md`` §6 and ``docs/03-data-model.md`` §6, including the
T-S11 acceptance case.
"""

from datetime import datetime

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from quizforge.domain.enums import QuestionType, ReviewStatus
from quizforge.errors import ErrorCode, QuizForgeError
from quizforge.persistence.models import Bank, Document, IssueFlag, Question
from quizforge.persistence.repositories import (
    BankRepository,
    DocumentRepository,
    IssueFlagRepository,
    QuestionRepository,
)
from quizforge.services.issue_service import IssueService


def _seed_question(
    session: Session,
    stem: str = "2 + 2 等于多少？",
    bank_name: str = "计算机网络",
) -> tuple[Bank, Document, Question]:
    """Create a bank -> document -> question chain and commit it."""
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


def _question_snapshot(question: Question) -> dict[str, object]:
    return {
        "id": question.id,
        "document_id": question.document_id,
        "order_index": question.order_index,
        "question_no": question.question_no,
        "type": question.type,
        "stem": question.stem,
        "options": question.options,
        "answer": question.answer,
        "analysis": question.analysis,
        "review_status": question.review_status,
        "source_excerpt": question.source_excerpt,
        "created_at": question.created_at,
        "updated_at": question.updated_at,
    }


def test_create_issue_with_empty_note_is_allowed(db_session: Session) -> None:
    _, _, question = _seed_question(db_session)

    issue = IssueService(db_session).create_issue(question.id, "")

    assert issue.note == ""
    assert issue.question_id == question.id


def test_create_issue_with_200_char_note_is_allowed(db_session: Session) -> None:
    _, _, question = _seed_question(db_session)
    note = "备" * 200

    issue = IssueService(db_session).create_issue(question.id, note)

    assert issue.note == note


def test_create_issue_with_201_char_note_raises_invalid_input(db_session: Session) -> None:
    _, _, question = _seed_question(db_session)

    with pytest.raises(QuizForgeError) as error:
        IssueService(db_session).create_issue(question.id, "备" * 201)

    assert error.value.code == ErrorCode.INVALID_INPUT


def test_create_issue_for_missing_question_raises_not_found(db_session: Session) -> None:
    with pytest.raises(QuizForgeError) as error:
        IssueService(db_session).create_issue(999, "note")

    assert error.value.code == ErrorCode.QUESTION_NOT_FOUND


def test_flag_same_question_twice_creates_two_records_and_keeps_question_unchanged(
    db_session: Session,
) -> None:
    """T-S11: 同一题标记两次生成两条记录，且原题任何字段（含 updated_at/review_status）不变。"""
    _, _, question = _seed_question(db_session, stem="这是判断题。")
    snapshot = _question_snapshot(question)

    service = IssueService(db_session)
    first = service.create_issue(question.id, "选项疑似截断")
    second = service.create_issue(question.id, "答案存疑")

    assert first.id != second.id
    rows = db_session.scalars(
        select(IssueFlag).where(IssueFlag.question_id == question.id).order_by(IssueFlag.id)
    ).all()
    assert [row.id for row in rows] == [first.id, second.id]

    # The underlying Question row must be completely unchanged.
    db_session.expire_all()
    fresh = db_session.get(Question, question.id)
    assert fresh is not None
    for column, value in snapshot.items():
        assert getattr(fresh, column) == value
    assert fresh.updated_at == snapshot["updated_at"]
    assert fresh.review_status == ReviewStatus.UNVERIFIED


def test_list_issues_empty_returns_zero_total(db_session: Session) -> None:
    page = IssueService(db_session).list_issues()

    assert page.total == 0
    assert page.items == []


def test_list_issues_orders_desc_and_paginates_with_bank_provenance(db_session: Session) -> None:
    bank, document, question = _seed_question(db_session, stem="短题干")
    long_stem = "甲" * 100
    long_question = QuestionRepository(db_session).create(
        Question(document_id=document.id, order_index=2, type=QuestionType.JUDGE, stem=long_stem)
    )
    db_session.commit()

    repo = IssueFlagRepository(db_session)
    repo.create(IssueFlag(question_id=question.id, note="old", created_at=datetime(2026, 1, 1)))
    repo.create(IssueFlag(question_id=long_question.id, note="mid", created_at=datetime(2026, 1, 2)))
    repo.create(IssueFlag(question_id=long_question.id, note="new", created_at=datetime(2026, 1, 3)))
    db_session.commit()

    service = IssueService(db_session)
    page = service.list_issues(skip=0, limit=2)

    assert page.total == 3
    assert page.skip == 0
    assert page.limit == 2
    assert [item.note for item in page.items] == ["new", "mid"]

    newest = page.items[0]
    assert newest.bank_id == bank.id
    assert newest.bank_name == bank.name
    assert newest.stem_excerpt == long_stem[:60]
    assert len(newest.stem_excerpt) == 60

    second = service.list_issues(skip=2, limit=2)
    assert second.total == 3
    assert [item.note for item in second.items] == ["old"]
    assert second.items[0].stem_excerpt == question.stem


def test_delete_issue_removes_only_flag_and_keeps_question(db_session: Session) -> None:
    _, _, question = _seed_question(db_session)
    service = IssueService(db_session)
    issue = service.create_issue(question.id, "note")
    snapshot = _question_snapshot(question)

    result = service.delete_issue(issue.id)

    assert result.deleted is True
    assert db_session.get(IssueFlag, issue.id) is None

    db_session.expire_all()
    fresh = db_session.get(Question, question.id)
    assert fresh is not None
    for column, value in snapshot.items():
        assert getattr(fresh, column) == value


def test_delete_missing_issue_raises_not_found(db_session: Session) -> None:
    with pytest.raises(QuizForgeError) as error:
        IssueService(db_session).delete_issue(999)

    assert error.value.code == ErrorCode.ISSUE_NOT_FOUND


def test_create_issue_rolls_back_when_persistence_fails(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, _, question = _seed_question(db_session)
    original_create = IssueFlagRepository.create

    def failing_create(self: IssueFlagRepository, entity: IssueFlag) -> IssueFlag:
        original_create(self, entity)
        raise RuntimeError("commit failure")

    monkeypatch.setattr(IssueFlagRepository, "create", failing_create)

    with pytest.raises(RuntimeError):
        IssueService(db_session).create_issue(question.id, "note")

    assert db_session.scalar(select(func.count()).select_from(IssueFlag)) == 0


def test_delete_issue_rolls_back_when_persistence_fails(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, _, question = _seed_question(db_session)
    service = IssueService(db_session)
    issue = service.create_issue(question.id, "note")
    original_delete = IssueFlagRepository.delete

    def failing_delete(self: IssueFlagRepository, entity: IssueFlag) -> None:
        original_delete(self, entity)
        raise RuntimeError("delete failure")

    monkeypatch.setattr(IssueFlagRepository, "delete", failing_delete)

    with pytest.raises(RuntimeError):
        service.delete_issue(issue.id)

    assert db_session.get(IssueFlag, issue.id) is not None
