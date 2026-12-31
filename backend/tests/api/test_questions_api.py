"""Independent QA API tests for /api/v1/questions (T-08, FR-05 / FR-06)."""

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from quizforge.api import questions
from quizforge.config import Settings
from quizforge.domain.enums import QuestionType, ReviewStatus
from quizforge.persistence.database import create_session_factory
from quizforge.persistence.models import Bank, Document, Question
from tests.conftest import create_test_app


@pytest.fixture
def q_client(test_settings: Settings, db_engine: Engine) -> Iterator[TestClient]:
    app = create_test_app(test_settings, db_engine, questions.router)
    with TestClient(app, raise_server_exceptions=False) as test_client:
        yield test_client


@pytest.fixture
def ids(db_engine: Engine) -> dict[str, int]:
    with create_session_factory(db_engine)() as session:
        bank = Bank(name="网络")
        session.add(bank)
        session.flush()
        docs = []
        for seed, name in enumerate(("a.docx", "b.docx"), start=1):
            doc = Document(
                bank_id=bank.id, filename=name, file_hash=f"{seed:064x}", file_path=f"u/{seed}"
            )
            session.add(doc)
            session.flush()
            docs.append(doc)
        questions_rows = []
        for doc, order in ((docs[1], 1), (docs[0], 2), (docs[0], 1)):
            row = Question(
                document_id=doc.id, order_index=order, question_no=str(order),
                type=QuestionType.SINGLE, stem=f"题干{order}",
                options=[{"key": "A", "text": "x"}, {"key": "B", "text": "y"}],
                answer="A", analysis="析", review_status=ReviewStatus.UNVERIFIED,
                source_excerpt=f"原文{order}",
            )
            session.add(row)
            questions_rows.append(row)
        session.commit()
        return {
            "bank": bank.id, "doc1": docs[0].id, "doc2": docs[1].id,
            "q_first": questions_rows[2].id,
        }


def test_list_questions_ordering_filters_pagination(
    q_client: TestClient, ids: dict[str, int]
) -> None:
    body = q_client.get("/api/v1/questions").json()
    assert body["total"] == 3 and body["skip"] == 0 and body["limit"] == 20
    pairs = [(i["document_id"], i["order_index"]) for i in body["items"]]
    assert pairs == sorted(pairs)

    body = q_client.get(f"/api/v1/questions?document_id={ids['doc1']}").json()
    assert [i["order_index"] for i in body["items"]] == [1, 2]
    body = q_client.get(f"/api/v1/questions?bank_id={ids['bank']}&skip=1&limit=1").json()
    assert body["total"] == 3 and len(body["items"]) == 1
    assert body["skip"] == 1 and body["limit"] == 1
    assert q_client.get("/api/v1/questions?bank_id=999").json()["total"] == 0


def test_list_questions_param_bounds_rejected(q_client: TestClient) -> None:
    assert q_client.get("/api/v1/questions?limit=101").status_code in (400, 422)
    assert q_client.get("/api/v1/questions?limit=0").status_code in (400, 422)
    assert q_client.get("/api/v1/questions?skip=-1").status_code in (400, 422)


def test_get_question_detail_contract(q_client: TestClient, ids: dict[str, int]) -> None:
    response = q_client.get(f"/api/v1/questions/{ids['q_first']}")
    assert response.status_code == 200
    body = response.json()
    assert set(body) == {
        "id", "document_id", "bank_id", "order_index", "question_no", "type", "stem",
        "options", "answer", "analysis", "review_status", "source_excerpt",
        "source_filename", "created_at", "updated_at",
    }
    assert body["bank_id"] == ids["bank"]
    assert body["source_filename"] == "a.docx"
    assert body["source_excerpt"] == "原文1"
    assert body["type"] == "single"
    assert body["review_status"] == "unverified"


def test_t_a06_get_question_not_found_error_body(q_client: TestClient) -> None:
    response = q_client.get("/api/v1/questions/99999")
    assert response.status_code == 404
    error = response.json()["error"]
    assert set(response.json()) == {"error"}
    assert error["code"] == "QUESTION_NOT_FOUND"
    assert isinstance(error["message"], str) and error["message"]
    assert "detail" in error


def test_patch_question_success(q_client: TestClient, ids: dict[str, int]) -> None:
    response = q_client.patch(
        f"/api/v1/questions/{ids['q_first']}",
        json={"stem": "改后", "answer": "B", "order_index": 50, "question_no": "X"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["stem"] == "改后" and body["answer"] == "B"
    assert body["review_status"] == "corrected"
    assert body["order_index"] == 1 and body["question_no"] == "1"
    again = q_client.get(f"/api/v1/questions/{ids['q_first']}").json()
    assert again["stem"] == "改后"


def test_patch_question_empty_answer_stays_unverified(
    q_client: TestClient, ids: dict[str, int]
) -> None:
    response = q_client.patch(f"/api/v1/questions/{ids['q_first']}", json={"answer": ""})
    assert response.status_code == 200
    assert response.json()["review_status"] == "unverified"


def test_patch_question_not_found(q_client: TestClient) -> None:
    response = q_client.patch("/api/v1/questions/99999", json={"stem": "x"})
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "QUESTION_NOT_FOUND"


@pytest.mark.parametrize(
    ("payload", "rule"),
    [({"answer": "Z"}, "V4"), ({"stem": "A. 题"}, "V8"), ({"type": "judge"}, "V6")],
)
def test_patch_question_validation_failed_leaves_data_unchanged(
    q_client: TestClient,
    ids: dict[str, int],
    db_engine: Engine,
    payload: dict[str, str],
    rule: str,
) -> None:
    before = q_client.get(f"/api/v1/questions/{ids['q_first']}").json()
    response = q_client.patch(f"/api/v1/questions/{ids['q_first']}", json=payload)
    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "QUESTION_VALIDATION_FAILED"
    assert rule in error["detail"]["violations"]
    assert q_client.get(f"/api/v1/questions/{ids['q_first']}").json() == before
    with create_session_factory(db_engine)() as session:
        assert _count(session) == 3


def _count(session: Session) -> int:
    return len(session.scalars(select(Question)).all())
