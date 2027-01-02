"""v0.4.0 independent QA: read-only asset query API (GET /api/v1/assets/questions)."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from quizforge.config import Settings
from quizforge.domain.enums import JudgeStatus, QuestionType
from quizforge.persistence.models import AnswerRecord, Bank, Document, Question

URL = "/api/v1/assets/questions"
pytestmark = pytest.mark.usefixtures("seeded")


def _q(document: Document, order: int, kind: QuestionType, stem: str, *, source: str | None,
       answer: str = "A", digest: str | None = None) -> Question:
    options = [{"key": "A", "text": "甲"}, {"key": "B", "text": "乙"}] if kind is QuestionType.SINGLE else []
    if kind is QuestionType.JUDGE:
        answer = "true"
    if kind is QuestionType.FILL_BLANK:
        answer = json.dumps([["北京"]], ensure_ascii=False)
    return Question(
        document_id=document.id, order_index=order, question_no=str(order), type=kind, stem=stem,
        options=options, answer=answer, analysis="", extraction_source=source, content_hash=digest,
    )


@pytest.fixture
def seeded(db_session: Session) -> dict[str, Any]:
    banks = [Bank(name="题库甲"), Bank(name="题库乙")]
    db_session.add_all(banks)
    db_session.flush()
    docs = [
        Document(bank_id=banks[0].id, filename="a.docx", file_hash="a" * 64, file_path="uploads/1_a.docx"),
        Document(bank_id=banks[0].id, filename="b.docx", file_hash="b" * 64, file_path="uploads/2_b.docx"),
        Document(bank_id=banks[1].id, filename="c.docx", file_hash="c" * 64, file_path="uploads/3_c.docx"),
    ]
    db_session.add_all(docs)
    db_session.flush()
    questions = [
        _q(docs[0], 1, QuestionType.SINGLE, "苹果是什么？", source="rule", digest="1" * 64),
        _q(docs[0], 2, QuestionType.JUDGE, "地球是圆的 100%_match", source="llm", digest="2" * 64),
        _q(docs[0], 3, QuestionType.FILL_BLANK, "首都是____", source="manual", digest="3" * 64),
        _q(docs[1], 1, QuestionType.SINGLE, "香蕉是什么？", source="llm", digest="4" * 64),
        _q(docs[1], 2, QuestionType.SINGLE, "历史旧题（无来源）", source=None),
        _q(docs[2], 1, QuestionType.SINGLE, "橙子是什么？", source="rule", digest="5" * 64),
    ]
    db_session.add_all(questions)
    db_session.flush()
    base = datetime(2027, 1, 1, 12, 0, 0)

    def answer(question: Question, correct: bool | None, minutes: int, status: JudgeStatus | None = None) -> None:
        db_session.add(AnswerRecord(
            question_id=question.id, user_answer="A" if correct else "B", is_correct=correct,
            answered_at=base + timedelta(minutes=minutes), judge_status=status,
        ))

    # q0: wrong then right   -> latest right   -> NOT wrong_only
    answer(questions[0], False, 1)
    answer(questions[0], True, 2)
    # q1: right then wrong   -> latest wrong   -> wrong_only
    answer(questions[1], True, 1)
    answer(questions[1], False, 2)
    # q3: wrong graded, later pending self eval (is_correct None) -> still wrong
    answer(questions[3], False, 1)
    answer(questions[3], None, 2, JudgeStatus.PENDING_SELF_EVAL)
    # q5: never answered
    db_session.commit()
    return {"banks": banks, "docs": docs, "questions": questions}


def _get(client: TestClient, **params: Any) -> dict[str, Any]:
    response = client.get(URL, params=params)
    assert response.status_code == 200, response.text
    return response.json()  # type: ignore[no-any-return]


def _stems(body: dict[str, Any]) -> list[str]:
    return [item["stem"] for item in body["items"]]


def test_unfiltered_listing_has_full_detail_source_fields_and_stable_order(
    client: TestClient, seeded: dict[str, Any],
) -> None:
    body = _get(client)

    assert (body["total"], body["offset"], body["limit"]) == (6, 0, 20)
    assert _stems(body) == [
        "苹果是什么？", "地球是圆的 100%_match", "首都是____", "香蕉是什么？", "历史旧题（无来源）", "橙子是什么？",
    ]
    first = body["items"][0]
    assert set(first) >= {
        "id", "order_index", "question_no", "type", "stem", "document_id", "bank_id", "options", "answer",
        "analysis", "review_status", "source_excerpt", "source_filename", "created_at", "updated_at",
        "extraction_source", "content_hash", "import_job_id",
    }
    assert (first["bank_id"], first["source_filename"], first["extraction_source"]) == (
        seeded["banks"][0].id, "a.docx", "rule",
    )
    assert first["answer"] == "A" and first["content_hash"] == "1" * 64
    legacy = body["items"][4]
    assert (legacy["extraction_source"], legacy["content_hash"], legacy["import_job_id"]) == (None, None, None)
    assert body["items"][2]["answer"] == [["北京"]]


def test_filter_by_bank_and_document(client: TestClient, seeded: dict[str, Any]) -> None:
    bank_a, bank_b = (b.id for b in seeded["banks"])
    doc_a, doc_b, doc_c = (d.id for d in seeded["docs"])

    assert _get(client, bank_id=bank_a)["total"] == 5
    assert _stems(_get(client, bank_id=bank_b)) == ["橙子是什么？"]
    assert _get(client, document_id=doc_a)["total"] == 3
    assert _stems(_get(client, document_id=doc_b)) == ["香蕉是什么？", "历史旧题（无来源）"]
    assert _stems(_get(client, document_id=doc_c)) == ["橙子是什么？"]
    assert _get(client, bank_id=bank_b, document_id=doc_a)["total"] == 0
    assert _get(client, bank_id=99999)["items"] == []


def test_filter_by_question_type_and_extraction_source(client: TestClient) -> None:
    assert _get(client, question_type="single")["total"] == 4
    assert _stems(_get(client, question_type="judge")) == ["地球是圆的 100%_match"]
    assert _stems(_get(client, question_type="fill_blank")) == ["首都是____"]
    assert _get(client, question_type="short_answer")["total"] == 0

    assert _stems(_get(client, extraction_source="rule")) == ["苹果是什么？", "橙子是什么？"]
    assert _stems(_get(client, extraction_source="llm")) == ["地球是圆的 100%_match", "香蕉是什么？"]
    assert _stems(_get(client, extraction_source="manual")) == ["首都是____"]
    assert _stems(_get(client, question_type="single", extraction_source="llm")) == ["香蕉是什么？"]


def test_keyword_is_a_literal_substring_match(client: TestClient) -> None:
    assert _stems(_get(client, keyword="苹果")) == ["苹果是什么？"]
    assert _get(client, keyword="不存在的词")["total"] == 0
    # LIKE wildcards must be treated as literal characters.
    assert _stems(_get(client, keyword="100%_match")) == ["地球是圆的 100%_match"]
    assert _get(client, keyword="%")["total"] == 1
    assert _get(client, keyword="_")["total"] == 2  # "100%_match" and "首都是____"
    assert _get(client, keyword="")["total"] == 6  # empty keyword means no filter


def test_wrong_only_uses_latest_graded_attempt(client: TestClient) -> None:
    assert _stems(_get(client, wrong_only="true")) == ["地球是圆的 100%_match", "香蕉是什么？"]
    assert _get(client, wrong_only="false")["total"] == 6
    combined = _get(client, wrong_only="true", extraction_source="llm", question_type="single")
    assert _stems(combined) == ["香蕉是什么？"]


def test_pagination_total_is_independent_of_window(client: TestClient) -> None:
    page1 = _get(client, limit=4, offset=0)
    page2 = _get(client, limit=4, offset=4)
    page3 = _get(client, limit=4, offset=8)

    assert (page1["total"], page2["total"], page3["total"]) == (6, 6, 6)
    assert (len(page1["items"]), len(page2["items"]), len(page3["items"])) == (4, 2, 0)
    assert (page2["limit"], page2["offset"]) == (4, 4)
    assert _stems(page1) + _stems(page2) == _stems(_get(client))
    filtered = _get(client, question_type="single", limit=1, offset=2)
    assert filtered["total"] == 4 and len(filtered["items"]) == 1


@pytest.mark.parametrize(
    "params",
    [{"limit": 0}, {"limit": 101}, {"offset": -1}, {"question_type": "essay"},
     {"extraction_source": "telepathy"}, {"bank_id": "abc"}, {"wrong_only": "maybe"}],
)
def test_invalid_query_parameters_are_400(client: TestClient, params: dict[str, Any]) -> None:
    response = client.get(URL, params=params)
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "INVALID_INPUT"


def test_limit_upper_bound_is_accepted(client: TestClient) -> None:
    assert _get(client, limit=100)["limit"] == 100


def test_asset_endpoint_is_read_only(client: TestClient) -> None:
    for method in ("post", "put", "patch", "delete"):
        # The app maps Starlette's 405 to its standard 400 error envelope; either way nothing is written.
        assert getattr(client, method)(URL).status_code in {400, 405}


def test_asset_query_does_not_change_database(
    client: TestClient, db_engine: Engine, seeded: dict[str, Any],
) -> None:
    before = _get(client)
    _get(client, wrong_only="true", keyword="苹果")
    assert _get(client) == before
