"""Independent QA API tests for answers/records routers (T-09, FR-07 / FR-08).

``main.py`` does not mount these routers yet, so they are mounted on a local app via
``tests.conftest.create_test_app``. Verifies ``docs/05-api-contract.md`` §5 (T-A05).
"""

from collections.abc import Iterator
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from quizforge.api.answers import router as answers_router
from quizforge.api.records import router as records_router
from quizforge.domain.enums import QuestionType
from quizforge.persistence.models import AnswerRecord, Bank, Document, Question
from tests.conftest import create_test_app

BASE_TIME = datetime(2026, 1, 1, 12, 0, 0)
WRONG_FIELDS = {
    "question_id",
    "order_index",
    "question_no",
    "type",
    "stem",
    "user_answer",
    "correct_answer",
    "answered_at",
}


@pytest.fixture
def quiz_client(test_settings, db_engine) -> Iterator[TestClient]:
    application = create_test_app(test_settings, db_engine, answers_router, records_router)
    with TestClient(application, raise_server_exceptions=False) as test_client:
        yield test_client


def _seed_document(session: Session, name: str = "bank") -> Document:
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


def _seed_question(
    session: Session,
    document: Document,
    order_index: int = 1,
    question_type: QuestionType = QuestionType.SINGLE,
    answer: str = "A",
) -> Question:
    question = Question(
        document_id=document.id,
        order_index=order_index,
        question_no=f"Q{order_index}",
        type=question_type,
        stem=f"题干{order_index}",
        answer=answer,
        analysis="这是解析",
    )
    session.add(question)
    session.flush()
    return question


def _record_count(session: Session) -> int:
    session.expire_all()
    return session.scalar(select(func.count()).select_from(AnswerRecord)) or 0


def _post(client: TestClient, question_id: object, user_answer: object):
    return client.post(
        "/api/v1/answers", json={"question_id": question_id, "user_answer": user_answer}
    )


def test_post_answer_single_returns_contract_fields(
    db_session: Session, quiz_client: TestClient
) -> None:
    question = _seed_question(db_session, _seed_document(db_session))
    db_session.commit()

    response = _post(quiz_client, question.id, "a")

    assert response.status_code == 200
    body = response.json()
    assert set(body) == {
        "record_id",
        "question_id",
        "user_answer",
        "correct_answer",
        "is_correct",
        "analysis",
        "answer_missing",
    }
    assert body["question_id"] == question.id
    assert body["user_answer"] == "A"
    assert body["correct_answer"] == "A"
    assert body["is_correct"] is True
    assert body["analysis"] == "这是解析"
    assert body["answer_missing"] is False
    assert isinstance(body["record_id"], int)
    assert _record_count(db_session) == 1


def test_post_answer_single_wrong(db_session: Session, quiz_client: TestClient) -> None:
    question = _seed_question(db_session, _seed_document(db_session))
    db_session.commit()

    body = _post(quiz_client, question.id, "B").json()

    assert body["is_correct"] is False
    assert body["user_answer"] == "B"


def test_post_answer_multiple_is_order_insensitive(
    db_session: Session, quiz_client: TestClient
) -> None:
    question = _seed_question(
        db_session, _seed_document(db_session), question_type=QuestionType.MULTIPLE, answer="A,C"
    )
    db_session.commit()

    first = _post(quiz_client, question.id, "C,A")
    second = _post(quiz_client, question.id, "A,C")
    partial = _post(quiz_client, question.id, "A")

    assert first.status_code == second.status_code == 200
    assert first.json()["is_correct"] is True
    assert first.json()["user_answer"] == "A,C"
    assert second.json()["is_correct"] is True
    assert partial.json()["is_correct"] is False


def test_post_answer_judge_aliases(db_session: Session, quiz_client: TestClient) -> None:
    question = _seed_question(
        db_session, _seed_document(db_session), question_type=QuestionType.JUDGE, answer="对"
    )
    db_session.commit()

    chinese = _post(quiz_client, question.id, "对").json()
    english = _post(quiz_client, question.id, "true").json()

    assert chinese["is_correct"] is True
    assert english["is_correct"] is True
    assert chinese["user_answer"] == english["user_answer"] == "true"


def test_post_answer_empty_string_is_wrong_and_saved(
    db_session: Session, quiz_client: TestClient
) -> None:
    question = _seed_question(db_session, _seed_document(db_session))
    db_session.commit()

    response = _post(quiz_client, question.id, "")

    assert response.status_code == 200
    body = response.json()
    assert body["is_correct"] is False
    assert body["user_answer"] == ""
    assert _record_count(db_session) == 1


def test_post_answer_null_user_answer_is_invalid_input(
    db_session: Session, quiz_client: TestClient
) -> None:
    question = _seed_question(db_session, _seed_document(db_session))
    db_session.commit()

    response = _post(quiz_client, question.id, None)

    assert response.status_code == 400
    body = response.json()
    assert set(body) == {"error"}
    assert body["error"]["code"] == "INVALID_INPUT"
    assert _record_count(db_session) == 0


def test_post_answer_missing_standard_answer(
    db_session: Session, quiz_client: TestClient
) -> None:
    question = _seed_question(db_session, _seed_document(db_session), answer="")
    db_session.commit()

    response = _post(quiz_client, question.id, "A")

    assert response.status_code == 200
    body = response.json()
    assert body["is_correct"] is False
    assert body["answer_missing"] is True
    assert body["correct_answer"] == ""
    assert _record_count(db_session) == 1


def test_post_answer_unknown_question_is_404(
    db_session: Session, quiz_client: TestClient
) -> None:
    response = _post(quiz_client, 424242, "A")

    assert response.status_code == 404
    body = response.json()
    assert set(body) == {"error"}
    assert body["error"]["code"] == "QUESTION_NOT_FOUND"
    assert _record_count(db_session) == 0


def test_post_answer_invalid_question_id_type_is_400(quiz_client: TestClient) -> None:
    response = _post(quiz_client, "abc", "A")

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "INVALID_INPUT"


def test_wrong_records_flow_wrong_then_right_is_removed(
    db_session: Session, quiz_client: TestClient
) -> None:
    question = _seed_question(db_session, _seed_document(db_session))
    db_session.commit()

    _post(quiz_client, question.id, "B")
    assert quiz_client.get("/api/v1/records/wrong").json()["total"] == 1
    _post(quiz_client, question.id, "A")

    body = quiz_client.get("/api/v1/records/wrong").json()
    assert body["items"] == []
    assert body["total"] == 0


def test_wrong_records_exact_fields_dedupe_and_order(
    db_session: Session, quiz_client: TestClient
) -> None:
    document = _seed_document(db_session)
    q1 = _seed_question(db_session, document, 1)
    q2 = _seed_question(db_session, document, 2)
    db_session.commit()

    _post(quiz_client, q1.id, "B")
    _post(quiz_client, q2.id, "C")
    _post(quiz_client, q1.id, "D")

    response = quiz_client.get("/api/v1/records/wrong")

    assert response.status_code == 200
    body = response.json()
    assert set(body) == {"items", "total", "skip", "limit"}
    assert body["total"] == 2
    assert body["skip"] == 0
    assert body["limit"] == 20
    assert [item["question_id"] for item in body["items"]] == [q1.id, q2.id]
    first = body["items"][0]
    assert set(first) == WRONG_FIELDS
    assert first["order_index"] == 1
    assert first["question_no"] == "Q1"
    assert first["type"] == "single"
    assert first["stem"] == "题干1"
    assert first["user_answer"] == "D"
    assert first["correct_answer"] == "A"
    assert first["answered_at"]
    assert body["items"][0]["answered_at"] >= body["items"][1]["answered_at"]


def test_wrong_records_pagination_and_bank_filter(
    db_session: Session, quiz_client: TestClient
) -> None:
    doc_a = _seed_document(db_session, "bank-a")
    doc_b = _seed_document(db_session, "bank-b")
    questions_a = [_seed_question(db_session, doc_a, index) for index in range(1, 5)]
    question_b = _seed_question(db_session, doc_b, 1)
    for index, question in enumerate([*questions_a, question_b]):
        db_session.add(
            AnswerRecord(
                question_id=question.id,
                user_answer="B",
                is_correct=False,
                answered_at=BASE_TIME + timedelta(minutes=index),
            )
        )
    db_session.commit()

    page = quiz_client.get(
        "/api/v1/records/wrong", params={"bank_id": doc_a.bank_id, "skip": 1, "limit": 2}
    ).json()
    other = quiz_client.get("/api/v1/records/wrong", params={"bank_id": doc_b.bank_id}).json()
    everything = quiz_client.get("/api/v1/records/wrong").json()

    assert page["total"] == 4
    assert page["skip"] == 1 and page["limit"] == 2
    assert [item["question_id"] for item in page["items"]] == [
        questions_a[2].id,
        questions_a[1].id,
    ]
    assert [item["question_id"] for item in other["items"]] == [question_b.id]
    assert other["total"] == 1
    assert everything["total"] == 5


@pytest.mark.parametrize(
    "params", [{"skip": -1}, {"limit": 0}, {"limit": 101}, {"skip": "x"}, {"bank_id": "x"}]
)
def test_wrong_records_rejects_invalid_query(quiz_client: TestClient, params: dict) -> None:
    response = quiz_client.get("/api/v1/records/wrong", params=params)

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "INVALID_INPUT"
