"""Independent QA tests for QuestionService (T-08, FR-05 / FR-06 / NFR-07)."""

from datetime import datetime, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from quizforge.domain.enums import QuestionType, ReviewStatus
from quizforge.domain.schemas import QuestionPatch
from quizforge.errors import ErrorCode, QuizForgeError
from quizforge.persistence.models import Bank, Document, Question
from quizforge.services.question_service import QuestionService

OLD_TIME = datetime(2020, 1, 1, 0, 0, 0)


def _bank(session: Session, name: str) -> Bank:
    bank = Bank(name=name)
    session.add(bank)
    session.flush()
    return bank


def _document(session: Session, bank: Bank, filename: str, seed: int) -> Document:
    document = Document(
        bank_id=bank.id,
        filename=filename,
        file_hash=f"{seed:064x}",
        file_path=f"uploads/{seed}.docx",
    )
    session.add(document)
    session.flush()
    return document


def _question(
    session: Session,
    document: Document,
    order_index: int,
    *,
    type_: QuestionType = QuestionType.SINGLE,
    stem: str = "2 + 2 等于多少？",
    options: list[dict[str, str]] | None = None,
    answer: str = "A",
    analysis: str = "解析",
    review_status: ReviewStatus = ReviewStatus.UNVERIFIED,
) -> Question:
    if options is None:
        options = (
            []
            if type_ is QuestionType.JUDGE
            else [{"key": "A", "text": "4"}, {"key": "B", "text": "5"}, {"key": "C", "text": "6"}]
        )
    question = Question(
        document_id=document.id,
        order_index=order_index,
        question_no=str(order_index),
        type=type_,
        stem=stem,
        options=options,
        answer=answer,
        analysis=analysis,
        review_status=review_status,
        source_excerpt=f"原文{order_index}",
        created_at=OLD_TIME,
        updated_at=OLD_TIME,
    )
    session.add(question)
    session.flush()
    return question


@pytest.fixture
def seeded(db_session: Session) -> dict[str, object]:
    bank1 = _bank(db_session, "网络")
    bank2 = _bank(db_session, "操作系统")
    doc1 = _document(db_session, bank1, "a.docx", 1)
    doc2 = _document(db_session, bank1, "b.docx", 2)
    doc3 = _document(db_session, bank2, "c.docx", 3)
    # Insert deliberately out of order to prove ORDER BY is applied.
    q_d2_1 = _question(db_session, doc2, 1)
    q_d1_2 = _question(db_session, doc1, 2)
    q_d1_1 = _question(db_session, doc1, 1)
    q_d3_1 = _question(db_session, doc3, 1)
    db_session.commit()
    return {
        "bank1": bank1, "bank2": bank2, "doc1": doc1, "doc2": doc2, "doc3": doc3,
        "q_d2_1": q_d2_1, "q_d1_2": q_d1_2, "q_d1_1": q_d1_1, "q_d3_1": q_d3_1,
    }


def _snapshot(session: Session, question_id: int) -> dict[str, object]:
    session.expire_all()
    row = session.get(Question, question_id)
    assert row is not None
    return {
        column.name: getattr(row, column.name) for column in Question.__table__.columns
    }


def test_list_questions_ordered_by_document_then_order_index(
    db_session: Session, seeded: dict[str, object]
) -> None:
    page = QuestionService(db_session).list_questions(limit=100)
    pairs = [(item.document_id, item.order_index) for item in page.items]
    assert pairs == sorted(pairs)
    assert page.total == 4
    assert page.skip == 0 and page.limit == 100
    assert len(pairs) == 4


def test_list_questions_filters_and_pagination(
    db_session: Session, seeded: dict[str, object]
) -> None:
    service = QuestionService(db_session)
    bank1: Bank = seeded["bank1"]  # type: ignore[assignment]
    doc1: Document = seeded["doc1"]  # type: ignore[assignment]

    by_bank = service.list_questions(bank_id=bank1.id)
    assert by_bank.total == 3
    assert {item.bank_id for item in by_bank.items} == {bank1.id}

    by_doc = service.list_questions(document_id=doc1.id)
    assert by_doc.total == 2
    assert [item.order_index for item in by_doc.items] == [1, 2]

    both = service.list_questions(bank_id=bank1.id, document_id=doc1.id)
    assert both.total == 2

    mismatch = service.list_questions(bank_id=999, document_id=doc1.id)
    assert mismatch.total == 0 and mismatch.items == []

    page1 = service.list_questions(skip=0, limit=3)
    page2 = service.list_questions(skip=3, limit=3)
    assert page1.total == page2.total == 4
    assert len(page1.items) == 3 and len(page2.items) == 1
    assert page2.skip == 3 and page2.limit == 3
    ids = [item.id for item in page1.items + page2.items]
    assert len(set(ids)) == 4

    empty = service.list_questions(skip=10, limit=5)
    assert empty.items == [] and empty.total == 4


def test_get_question_returns_contract_fields(
    db_session: Session, seeded: dict[str, object]
) -> None:
    q: Question = seeded["q_d1_1"]  # type: ignore[assignment]
    bank1: Bank = seeded["bank1"]  # type: ignore[assignment]
    detail = QuestionService(db_session).get_question(q.id)
    assert detail.id == q.id
    assert detail.bank_id == bank1.id
    assert detail.source_filename == "a.docx"
    assert detail.source_excerpt == "原文1"
    assert detail.question_no == "1"
    assert detail.review_status is ReviewStatus.UNVERIFIED
    assert [option.key for option in detail.options] == ["A", "B", "C"]


def test_t_a06_get_question_not_found(db_session: Session) -> None:
    with pytest.raises(QuizForgeError) as caught:
        QuestionService(db_session).get_question(424242)
    assert caught.value.code is ErrorCode.QUESTION_NOT_FOUND
    assert caught.value.status_code == 404


def test_t_s07_valid_edit_updates_fields_and_marks_corrected(
    db_session: Session, seeded: dict[str, object]
) -> None:
    q: Question = seeded["q_d1_1"]  # type: ignore[assignment]
    before = _snapshot(db_session, q.id)
    detail = QuestionService(db_session).update_question(
        q.id,
        QuestionPatch(
            stem="新题干", answer="B", analysis="新解析",
            options=[{"key": "A", "text": "x"}, {"key": "B", "text": "y"}],  # type: ignore[list-item]
        ),
    )
    assert detail.stem == "新题干"
    assert detail.answer == "B"
    assert detail.analysis == "新解析"
    assert [option.text for option in detail.options] == ["x", "y"]
    assert detail.review_status is ReviewStatus.CORRECTED
    assert detail.updated_at > OLD_TIME + timedelta(days=1)

    after = _snapshot(db_session, q.id)
    assert after["stem"] == "新题干"
    assert after["review_status"] is ReviewStatus.CORRECTED
    assert after["updated_at"] > before["updated_at"]  # type: ignore[operator]
    for field in ("order_index", "question_no", "document_id", "source_excerpt", "created_at"):
        assert after[field] == before[field]


def test_partial_update_preserves_untouched_fields(
    db_session: Session, seeded: dict[str, object]
) -> None:
    q: Question = seeded["q_d1_1"]  # type: ignore[assignment]
    before = _snapshot(db_session, q.id)
    detail = QuestionService(db_session).update_question(q.id, QuestionPatch(analysis="只改解析"))
    assert detail.analysis == "只改解析"
    after = _snapshot(db_session, q.id)
    for field in ("type", "stem", "options", "answer", "order_index", "question_no"):
        assert after[field] == before[field]
    assert after["review_status"] is ReviewStatus.CORRECTED  # answer "A" non-empty


def test_read_only_fields_in_payload_are_ignored(
    db_session: Session, seeded: dict[str, object]
) -> None:
    q: Question = seeded["q_d1_1"]  # type: ignore[assignment]
    before = _snapshot(db_session, q.id)
    payload = QuestionPatch.model_validate(
        {
            "stem": "合法新题干",
            "order_index": 99,
            "question_no": "ZZ",
            "document_id": 12345,
            "source_excerpt": "篡改",
            "review_status": "verified",
        }
    )
    detail = QuestionService(db_session).update_question(q.id, payload)
    assert detail.stem == "合法新题干"
    after = _snapshot(db_session, q.id)
    for field in ("order_index", "question_no", "document_id", "source_excerpt"):
        assert after[field] == before[field]
    assert after["review_status"] is ReviewStatus.CORRECTED


def test_empty_answer_edit_keeps_unverified(
    db_session: Session, seeded: dict[str, object]
) -> None:
    q: Question = seeded["q_d1_1"]  # type: ignore[assignment]
    detail = QuestionService(db_session).update_question(q.id, QuestionPatch(answer=""))
    assert detail.answer == ""
    assert detail.review_status is ReviewStatus.UNVERIFIED
    assert _snapshot(db_session, q.id)["review_status"] is ReviewStatus.UNVERIFIED


def test_clearing_answer_of_corrected_question_resets_to_unverified(
    db_session: Session,
) -> None:
    bank = _bank(db_session, "b")
    doc = _document(db_session, bank, "d.docx", 9)
    q = _question(db_session, doc, 1, review_status=ReviewStatus.CORRECTED)
    db_session.commit()
    detail = QuestionService(db_session).update_question(q.id, QuestionPatch(answer=""))
    assert detail.review_status is ReviewStatus.UNVERIFIED


def test_empty_answer_on_unanswered_question_non_answer_edit_stays_unverified(
    db_session: Session,
) -> None:
    bank = _bank(db_session, "b")
    doc = _document(db_session, bank, "d.docx", 9)
    q = _question(db_session, doc, 1, type_=QuestionType.JUDGE, answer="")
    db_session.commit()
    detail = QuestionService(db_session).update_question(q.id, QuestionPatch(analysis="补充"))
    assert detail.review_status is ReviewStatus.UNVERIFIED
    assert detail.analysis == "补充"


def test_type_change_to_judge_with_valid_fields(db_session: Session) -> None:
    bank = _bank(db_session, "b")
    doc = _document(db_session, bank, "d.docx", 9)
    q = _question(db_session, doc, 1)
    db_session.commit()
    detail = QuestionService(db_session).update_question(
        q.id, QuestionPatch(type="judge", options=[], answer="true")
    )
    assert detail.type is QuestionType.JUDGE
    assert detail.options == []
    assert detail.answer == "true"
    assert detail.review_status is ReviewStatus.CORRECTED


@pytest.mark.parametrize(
    ("payload", "rule"),
    [
        (QuestionPatch(answer="Z"), "V4"),
        (QuestionPatch(type="judge", answer="true"), "V6"),  # options still non-empty
        (QuestionPatch(stem="A. 下列哪个正确"), "V8"),
        (QuestionPatch(stem="   "), "V2"),
        (QuestionPatch(type="essay"), "V1"),
        (QuestionPatch(options=[{"key": "A", "text": "only"}]), "V3"),  # type: ignore[list-item]
        (QuestionPatch(type="multiple", answer="B,A"), "V5"),
    ],
)
def test_t_s08_invalid_edit_rejected_and_row_unchanged(
    db_session: Session, seeded: dict[str, object], payload: QuestionPatch, rule: str
) -> None:
    q: Question = seeded["q_d1_1"]  # type: ignore[assignment]
    before = _snapshot(db_session, q.id)
    with pytest.raises(QuizForgeError) as caught:
        QuestionService(db_session).update_question(q.id, payload)
    assert caught.value.code is ErrorCode.QUESTION_VALIDATION_FAILED
    assert caught.value.status_code == 422
    assert rule in caught.value.detail["violations"]  # type: ignore[index]
    assert _snapshot(db_session, q.id) == before


def test_update_question_not_found(db_session: Session) -> None:
    with pytest.raises(QuizForgeError) as caught:
        QuestionService(db_session).update_question(777, QuestionPatch(stem="x"))
    assert caught.value.code is ErrorCode.QUESTION_NOT_FOUND


def test_update_only_touches_target_row(
    db_session: Session, seeded: dict[str, object]
) -> None:
    target: Question = seeded["q_d1_1"]  # type: ignore[assignment]
    other: Question = seeded["q_d1_2"]  # type: ignore[assignment]
    other_before = _snapshot(db_session, other.id)
    QuestionService(db_session).update_question(target.id, QuestionPatch(stem="改"))
    assert _snapshot(db_session, other.id) == other_before
    assert len(db_session.scalars(select(Question)).all()) == 4
