"""Independent QA service tests for QuizService / RecordService (T-09, FR-07 / FR-08).

Uses a real temporary SQLite database. Covers acceptance cases T-S09 and T-S10.
"""

from datetime import datetime, timedelta

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from quizforge.domain.enums import QuestionType
from quizforge.errors import ErrorCode, QuizForgeError
from quizforge.persistence.models import AnswerRecord, Bank, Document, Question
from quizforge.services.quiz_service import QuizService
from quizforge.services.record_service import RecordService

BASE_TIME = datetime(2026, 1, 1, 12, 0, 0)


def _seed_bank(session: Session, name: str) -> Document:
    bank = Bank(name=name)
    session.add(bank)
    session.flush()
    document = Document(
        bank_id=bank.id,
        filename=f"{name}.docx",
        file_hash=f"{bank.id:064x}",
        file_path=f"uploads/{bank.id}.docx",
    )
    session.add(document)
    session.flush()
    return document


def _add_question(
    session: Session,
    document: Document,
    order_index: int,
    question_type: QuestionType = QuestionType.SINGLE,
    answer: str = "A",
    analysis: str = "解析文本",
) -> Question:
    question = Question(
        document_id=document.id,
        order_index=order_index,
        question_no=str(order_index),
        type=question_type,
        stem=f"题干{order_index}",
        answer=answer,
        analysis=analysis,
    )
    session.add(question)
    session.flush()
    return question


def _add_record(
    session: Session, question_id: int, user_answer: str, correct: bool, minutes: int
) -> AnswerRecord:
    record = AnswerRecord(
        question_id=question_id,
        user_answer=user_answer,
        is_correct=correct,
        answered_at=BASE_TIME + timedelta(minutes=minutes),
    )
    session.add(record)
    session.flush()
    return record


def _record_count(session: Session) -> int:
    return session.scalar(select(func.count()).select_from(AnswerRecord)) or 0


def test_submit_answer_correct_persists_normalized_record(db_session: Session) -> None:
    document = _seed_bank(db_session, "bank")
    question = _add_question(db_session, document, 1, answer="A")
    db_session.commit()

    response = QuizService(db_session).submit_answer(question.id, " a ")

    assert response.is_correct is True
    assert response.user_answer == "A"
    assert response.correct_answer == "A"
    assert response.analysis == "解析文本"
    assert response.answer_missing is False
    stored = db_session.get(AnswerRecord, response.record_id)
    assert stored is not None
    assert stored.user_answer == "A"
    assert stored.is_correct is True
    assert stored.question_id == question.id


def test_submit_answer_multiple_is_order_insensitive(db_session: Session) -> None:
    document = _seed_bank(db_session, "bank")
    question = _add_question(db_session, document, 1, QuestionType.MULTIPLE, answer="A,C")
    db_session.commit()
    service = QuizService(db_session)

    first = service.submit_answer(question.id, "C,A")
    second = service.submit_answer(question.id, "A，C".replace("，", ","))
    wrong = service.submit_answer(question.id, "A")

    assert first.is_correct and first.user_answer == "A,C"
    assert second.is_correct
    assert wrong.is_correct is False
    assert _record_count(db_session) == 3


def test_submit_answer_judge_aliases(db_session: Session) -> None:
    document = _seed_bank(db_session, "bank")
    question = _add_question(db_session, document, 1, QuestionType.JUDGE, answer="对")
    db_session.commit()
    service = QuizService(db_session)

    by_alias = service.submit_answer(question.id, "对")
    by_english = service.submit_answer(question.id, "true")
    opposite = service.submit_answer(question.id, "错")

    assert by_alias.is_correct and by_english.is_correct
    assert by_alias.user_answer == by_english.user_answer == "true"
    assert opposite.is_correct is False
    assert opposite.user_answer == "false"


def test_submit_empty_user_answer_is_wrong_but_recorded(db_session: Session) -> None:
    document = _seed_bank(db_session, "bank")
    question = _add_question(db_session, document, 1, answer="A")
    db_session.commit()

    response = QuizService(db_session).submit_answer(question.id, "")

    assert response.is_correct is False
    assert response.user_answer == ""
    assert response.answer_missing is False
    assert _record_count(db_session) == 1


def test_submit_with_missing_standard_answer_is_marked_missing(db_session: Session) -> None:
    document = _seed_bank(db_session, "bank")
    question = _add_question(db_session, document, 1, answer="")
    db_session.commit()

    response = QuizService(db_session).submit_answer(question.id, "A")

    assert response.is_correct is False
    assert response.answer_missing is True
    assert response.correct_answer == ""
    assert _record_count(db_session) == 1


def test_submit_unknown_question_raises_and_writes_nothing(db_session: Session) -> None:
    with pytest.raises(QuizForgeError) as excinfo:
        QuizService(db_session).submit_answer(9999, "A")

    assert excinfo.value.code == ErrorCode.QUESTION_NOT_FOUND
    assert _record_count(db_session) == 0


def test_submit_rolls_back_on_failure_after_flush(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    document = _seed_bank(db_session, "bank")
    question = _add_question(db_session, document, 1, answer="A")
    db_session.commit()

    def broken_commit() -> None:
        raise RuntimeError("commit failed")

    monkeypatch.setattr(db_session, "commit", broken_commit)

    with pytest.raises(RuntimeError):
        QuizService(db_session).submit_answer(question.id, "A")

    assert _record_count(db_session) == 0


def test_wrong_list_excludes_question_later_answered_correctly(db_session: Session) -> None:
    """T-S09: wrong first, right later -> not in the wrong list."""
    document = _seed_bank(db_session, "bank")
    question = _add_question(db_session, document, 1, answer="A")
    db_session.commit()
    quiz = QuizService(db_session)

    assert quiz.submit_answer(question.id, "B").is_correct is False
    assert RecordService(db_session).list_wrong_records().total == 1
    assert quiz.submit_answer(question.id, "A").is_correct is True

    page = RecordService(db_session).list_wrong_records()
    assert page.items == []
    assert page.total == 0


def test_wrong_list_excludes_question_with_wrong_then_right_by_timestamp(
    db_session: Session,
) -> None:
    document = _seed_bank(db_session, "bank")
    question = _add_question(db_session, document, 1)
    _add_record(db_session, question.id, "B", False, 1)
    _add_record(db_session, question.id, "A", True, 2)
    db_session.commit()

    assert RecordService(db_session).list_wrong_records().total == 0


def test_wrong_list_right_then_wrong_includes_question(db_session: Session) -> None:
    document = _seed_bank(db_session, "bank")
    question = _add_question(db_session, document, 1)
    _add_record(db_session, question.id, "A", True, 1)
    _add_record(db_session, question.id, "C", False, 2)
    db_session.commit()

    page = RecordService(db_session).list_wrong_records()

    assert page.total == 1
    assert page.items[0].user_answer == "C"


def test_wrong_list_same_question_wrong_twice_appears_once_with_latest(
    db_session: Session,
) -> None:
    """T-S10: dedupe by question, latest answer wins, ordered answered_at DESC."""
    document = _seed_bank(db_session, "bank")
    q1 = _add_question(db_session, document, 1)
    q2 = _add_question(db_session, document, 2)
    _add_record(db_session, q1.id, "B", False, 1)
    _add_record(db_session, q2.id, "C", False, 2)
    _add_record(db_session, q1.id, "D", False, 3)
    db_session.commit()

    page = RecordService(db_session).list_wrong_records()

    assert page.total == 2
    assert [item.question_id for item in page.items] == [q1.id, q2.id]
    assert page.items[0].user_answer == "D"
    assert page.items[0].answered_at == BASE_TIME + timedelta(minutes=3)
    assert page.items[1].user_answer == "C"
    assert page.items[0].correct_answer == "A"
    assert page.items[0].order_index == 1
    assert page.items[0].question_no == "1"
    assert page.items[0].stem == "题干1"


def test_wrong_list_via_quiz_service_twice_wrong_single_entry(db_session: Session) -> None:
    document = _seed_bank(db_session, "bank")
    question = _add_question(db_session, document, 1)
    db_session.commit()
    quiz = QuizService(db_session)

    quiz.submit_answer(question.id, "B")
    quiz.submit_answer(question.id, "C")

    page = RecordService(db_session).list_wrong_records()
    assert page.total == 1
    assert len(page.items) == 1
    assert page.items[0].user_answer == "C"


def test_wrong_list_bank_filter_isolates_banks(db_session: Session) -> None:
    doc_a = _seed_bank(db_session, "bank-a")
    doc_b = _seed_bank(db_session, "bank-b")
    qa = _add_question(db_session, doc_a, 1)
    qb = _add_question(db_session, doc_b, 1)
    _add_record(db_session, qa.id, "B", False, 1)
    _add_record(db_session, qb.id, "B", False, 2)
    db_session.commit()
    service = RecordService(db_session)

    only_a = service.list_wrong_records(bank_id=doc_a.bank_id)
    only_b = service.list_wrong_records(bank_id=doc_b.bank_id)
    everything = service.list_wrong_records()
    nothing = service.list_wrong_records(bank_id=99999)

    assert [item.question_id for item in only_a.items] == [qa.id]
    assert only_a.total == 1
    assert [item.question_id for item in only_b.items] == [qb.id]
    assert [item.question_id for item in everything.items] == [qb.id, qa.id]
    assert nothing.items == [] and nothing.total == 0


def test_wrong_list_pagination_keeps_total(db_session: Session) -> None:
    document = _seed_bank(db_session, "bank")
    questions = [_add_question(db_session, document, index) for index in range(1, 6)]
    for index, question in enumerate(questions):
        _add_record(db_session, question.id, "B", False, index)
    db_session.commit()
    service = RecordService(db_session)

    page = service.list_wrong_records(skip=1, limit=2)

    assert page.total == 5
    assert page.skip == 1 and page.limit == 2
    assert [item.question_id for item in page.items] == [questions[3].id, questions[2].id]
    assert service.list_wrong_records(skip=10, limit=2).items == []


def test_wrong_list_rolls_back_and_reraises_on_repository_failure(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    service = RecordService(db_session)

    def boom(**_: object) -> None:
        raise RuntimeError("db down")

    monkeypatch.setattr(service._records, "list_wrong", boom)

    with pytest.raises(RuntimeError):
        service.list_wrong_records()
