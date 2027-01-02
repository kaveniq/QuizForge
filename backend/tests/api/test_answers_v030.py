"""v0.3.0 grading: fill_blank, subjective AI/self_eval, override, wrong-book stats (FR-07 / FR-08)."""

from __future__ import annotations

import json
from collections.abc import Iterator

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from quizforge.api.answers import get_quiz_service, router as answers_router
from quizforge.api.deps import get_db, get_settings
from quizforge.api.records import router as records_router
from quizforge.config import Settings
from quizforge.domain.enums import JudgeMode, QuestionType
from quizforge.errors import ErrorCode, QuizForgeError
from quizforge.ingestion.llm_client import SubjectiveVerdict
from quizforge.persistence.models import AnswerRecord, Bank, Document, Question
from quizforge.services.quiz_service import QuizService
from tests.conftest import create_test_app


class FakeSubjectiveJudge:
    def __init__(
        self,
        verdict: SubjectiveVerdict | None = None,
        error: Exception | None = None,
    ) -> None:
        self.verdict = verdict or SubjectiveVerdict(
            is_correct=True, feedback="语义一致", matched_key_points=["要点"],
        )
        self.error = error
        self.calls: list[tuple] = []

    def grade_subjective(
        self, stem: str, reference: str, submission: str, key_points: list[str] | None,
    ) -> SubjectiveVerdict:
        self.calls.append((stem, reference, submission, key_points))
        if self.error is not None:
            raise self.error
        return self.verdict

    def extract(self, text: str, validation_error: str | None = None) -> str:
        raise RuntimeError("extract should not be called in grading tests")


def _make_quiz_app(
    test_settings: Settings,
    db_engine,
    judge: FakeSubjectiveJudge,
    *,
    subjective_mode: str = "ai",
) -> FastAPI:
    settings = test_settings.model_copy(update={"subjective_judge_mode": subjective_mode})
    application = create_test_app(settings, db_engine, answers_router, records_router)

    def override_quiz_service(db=Depends(get_db)) -> QuizService:
        return QuizService(db, settings, llm_client=judge)

    application.dependency_overrides[get_quiz_service] = override_quiz_service
    application.dependency_overrides[get_settings] = lambda: settings
    return application


@pytest.fixture
def subjective_judge() -> FakeSubjectiveJudge:
    return FakeSubjectiveJudge()


@pytest.fixture
def v030_quiz_client(
    test_settings: Settings, db_engine, subjective_judge: FakeSubjectiveJudge,
) -> Iterator[TestClient]:
    application = _make_quiz_app(test_settings, db_engine, subjective_judge)
    with TestClient(application, raise_server_exceptions=False) as client:
        yield client
    application.dependency_overrides.clear()


def _seed(
    session: Session,
    qtype: QuestionType,
    *,
    stem: str = "题干",
    answer: str | list,
    key_points: list[str] | None = None,
) -> Question:
    bank = Bank(name="v030")
    session.add(bank)
    session.flush()
    document = Document(
        bank_id=bank.id,
        filename="t.docx",
        file_hash="0" * 64,
        file_path="uploads/t.docx",
    )
    session.add(document)
    session.flush()
    stored = answer if isinstance(answer, str) else json.dumps(answer, ensure_ascii=False)
    question = Question(
        document_id=document.id,
        order_index=1,
        question_no="1",
        type=qtype,
        stem=stem,
        options=[] if qtype not in (QuestionType.SINGLE, QuestionType.MULTIPLE) else None,
        answer=stored,
        key_points=key_points,
        analysis="解析",
    )
    session.add(question)
    session.flush()
    return question


def test_fill_blank_blank_results_and_override_revert(
    db_session: Session, v030_quiz_client: TestClient,
) -> None:
    question = _seed(
        db_session,
        QuestionType.FILL_BLANK,
        stem="首都____，人口____。",
        answer=[["北京", "北平"], ["多"]],
    )
    db_session.commit()

    response = v030_quiz_client.post(
        "/api/v1/answers",
        json={"question_id": question.id, "user_answer": ["北平", "少"]},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["blank_results"] == [True, False]
    assert body["is_correct"] is False
    record_id = body["record_id"]

    override = v030_quiz_client.patch(
        f"/api/v1/answers/{record_id}/override",
        json={"is_correct": True},
    )
    assert override.status_code == 200
    assert override.json()["judge_mode"] == "manual_override"
    assert override.json()["is_correct"] is True

    revert = v030_quiz_client.patch(
        f"/api/v1/answers/{record_id}/override",
        json={"revert": True},
    )
    assert revert.status_code == 200
    assert revert.json()["is_correct"] is False
    assert revert.json()["judge_mode"] == "rule"

    db_session.expire_all()
    record = db_session.get(AnswerRecord, record_id)
    assert record is not None
    detail = record.judge_detail_json or {}
    assert "original_is_correct" not in detail


def test_subjective_ai_grading_success(
    db_session: Session,
    v030_quiz_client: TestClient,
    subjective_judge: FakeSubjectiveJudge,
) -> None:
    question = _seed(
        db_session,
        QuestionType.TERM_DEFINITION,
        answer="一组规则",
        key_points=["通信"],
    )
    db_session.commit()

    response = v030_quiz_client.post(
        "/api/v1/answers",
        json={"question_id": question.id, "user_answer": "通信协定"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["is_correct"] is True
    assert body["judge_mode"] == "ai"
    assert body["judge_status"] == "graded"
    assert subjective_judge.calls


def test_subjective_llm_failure_degrades_to_self_eval_not_500(
    db_session: Session,
    test_settings: Settings,
    db_engine,
) -> None:
    judge = FakeSubjectiveJudge(error=QuizForgeError(ErrorCode.LLM_TIMEOUT, "超时"))
    application = _make_quiz_app(test_settings, db_engine, judge)
    with TestClient(application, raise_server_exceptions=False) as client:
        question = _seed(db_session, QuestionType.SHORT_ANSWER, answer="参考答案")
        db_session.commit()
        response = client.post(
            "/api/v1/answers",
            json={"question_id": question.id, "user_answer": "我的答案"},
        )
    assert response.status_code == 200
    body = response.json()
    assert body["judge_mode"] == "self_eval"
    assert body["judge_status"] == "pending_self_eval"
    assert body["is_correct"] is None


def test_self_eval_mode_skips_llm(
    db_session: Session, test_settings: Settings, db_engine, subjective_judge: FakeSubjectiveJudge,
) -> None:
    application = _make_quiz_app(
        test_settings, db_engine, subjective_judge, subjective_mode="self_eval",
    )
    with TestClient(application, raise_server_exceptions=False) as client:
        question = _seed(db_session, QuestionType.SHORT_ANSWER, answer="标准")
        db_session.commit()
        response = client.post(
            "/api/v1/answers",
            json={"question_id": question.id, "user_answer": "作答"},
        )
    assert response.status_code == 200
    assert response.json()["judge_mode"] == "self_eval"
    assert not subjective_judge.calls


def test_pending_self_eval_excluded_from_wrong_records(
    db_session: Session, test_settings: Settings, db_engine,
) -> None:
    judge = FakeSubjectiveJudge(error=RuntimeError("down"))
    application = _make_quiz_app(test_settings, db_engine, judge)
    with TestClient(application, raise_server_exceptions=False) as client:
        question = _seed(db_session, QuestionType.SHORT_ANSWER, answer="标准")
        db_session.commit()
        submitted = client.post(
            "/api/v1/answers",
            json={"question_id": question.id, "user_answer": "作答"},
        ).json()
        record_id = submitted["record_id"]
        assert submitted["judge_status"] == "pending_self_eval"
        assert client.get("/api/v1/records/wrong").json()["total"] == 0

        graded = client.patch(
            f"/api/v1/answers/{record_id}/self-eval",
            json={"is_correct": False},
        )
        assert graded.status_code == 200
        assert graded.json()["judge_status"] == "graded"
        assert client.get("/api/v1/records/wrong").json()["total"] == 1


def test_subjective_manual_override_and_revert(
    db_session: Session, v030_quiz_client: TestClient, subjective_judge: FakeSubjectiveJudge,
) -> None:
    subjective_judge.verdict = SubjectiveVerdict(is_correct=False, feedback="不符", matched_key_points=[])
    question = _seed(db_session, QuestionType.TERM_DEFINITION, answer="定义")
    db_session.commit()
    record_id = v030_quiz_client.post(
        "/api/v1/answers",
        json={"question_id": question.id, "user_answer": "错答"},
    ).json()["record_id"]

    fixed = v030_quiz_client.patch(
        f"/api/v1/answers/{record_id}/override",
        json={"is_correct": True},
    )
    assert fixed.status_code == 200
    assert fixed.json()["judge_mode"] == "manual_override"

    reverted = v030_quiz_client.patch(
        f"/api/v1/answers/{record_id}/override",
        json={"revert": True},
    )
    assert reverted.status_code == 200
    assert reverted.json()["judge_mode"] == "ai"
    assert reverted.json()["is_correct"] is False