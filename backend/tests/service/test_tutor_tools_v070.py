"""v0.7.0 independent QA: unified tutor tools (success + structured error paths)."""

from __future__ import annotations

import json
import time
from typing import Any

import pytest
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from quizforge.config import Settings
from quizforge.domain.enums import MasteryLevel, QuestionType
from quizforge.domain.mastery import derive_knowledge_point
from quizforge.domain.tutor_schemas import GetStudyMemoryInput, GetStudyMemoryOutput
from quizforge.errors import ErrorCode
from quizforge.ingestion.llm_client import LLMChatResponse, LLMToolCall
from quizforge.persistence.models import StudyMemory
from quizforge.persistence.repositories import BankRepository, StudyMemoryRepository
from quizforge.services.study_memory_service import StudyMemoryService
from quizforge.services.tool_registry import ToolContext, ToolDefinition, ToolRegistry, build_tutor_tool_registry
from tests.tutor_v070_helpers import (
    FakeTutorLLMClient,
    make_variant_payload,
    seed_computer_network_bank,
)


def _registry_context(
    session: Session,
    settings: Settings,
    llm: FakeTutorLLMClient,
    session_factory: sessionmaker[Session],
    *,
    user_id: str = "default",
) -> tuple[ToolRegistry, ToolContext]:
    registry = build_tutor_tool_registry()
    ctx = ToolContext(
        session=session,
        settings=settings,
        user_id=user_id,
        llm_client=llm,
        session_factory=session_factory,
    )
    return registry, ctx


@pytest.fixture
def seeded(db_session: Session) -> dict[str, object]:
    return seed_computer_network_bank(db_session)


def test_get_wrong_question_stats_fuzzy_subject_and_top_k(
    db_session: Session,
    test_settings: Settings,
    db_engine,
    seeded: dict[str, object],
) -> None:
    registry, ctx = _registry_context(
        db_session, test_settings, FakeTutorLLMClient(), sessionmaker(bind=db_engine)
    )
    result = registry.execute(
        "get_wrong_question_stats",
        {"subject_name": "计网", "top_k": 5},
        ctx,
    )
    assert result.ok, result.error_message
    data = result.data or {}
    assert data["total_wrong_questions"] == 2
    banks = data["matched_banks"]
    assert len(banks) == 1
    assert banks[0]["bank_name"] == "计算机网络"
    weak = data["weak_knowledge_points"]
    assert len(weak) >= 1
    assert weak[0]["wrong_question_count"] >= 1


def test_search_questions_wrong_only_and_keyword(
    db_session: Session,
    test_settings: Settings,
    db_engine,
    seeded: dict[str, object],
) -> None:
    bank = seeded["bank"]
    registry, ctx = _registry_context(
        db_session, test_settings, FakeTutorLLMClient(), sessionmaker(bind=db_engine)
    )
    result = registry.execute(
        "search_questions",
        {"bank_id": bank.id, "keyword": "TCP", "wrong_only": True, "limit": 10},
        ctx,
    )
    assert result.ok
    items = (result.data or {})["items"]
    assert len(items) == 1
    assert "TCP" in items[0]["stem"]


def test_generate_variant_questions_mock_llm(
    db_session: Session,
    test_settings: Settings,
    db_engine,
    seeded: dict[str, object],
) -> None:
    bank = seeded["bank"]
    qid = seeded["questions"][0].id
    llm = FakeTutorLLMClient()
    payload = make_variant_payload(source_question_id=qid)
    llm.responses.append(
        LLMChatResponse(
            content="",
            tool_calls=[
                LLMToolCall(id="v1", name="submit_variant_questions", arguments=payload),
            ],
        )
    )
    registry, ctx = _registry_context(
        db_session, test_settings, llm, sessionmaker(bind=db_engine)
    )
    document = seeded["document"]
    kp = derive_knowledge_point(document.filename, "")
    result = registry.execute(
        "generate_variant_questions",
        {
            "knowledge_point": kp,
            "bank_id": bank.id,
            "source_question_ids": [qid],
            "count": 1,
        },
        ctx,
    )
    assert result.ok, result.error_message
    variants = (result.data or {})["variants"]
    assert len(variants) == 1
    assert variants[0]["source_question_id"] == qid


def test_grade_and_record_answer_updates_study_memory(
    db_session: Session,
    test_settings: Settings,
    db_engine,
    seeded: dict[str, object],
) -> None:
    bank = seeded["bank"]
    question = seeded["questions"][0]
    document = seeded["document"]
    kp = derive_knowledge_point(document.filename, "")
    registry, ctx = _registry_context(
        db_session, test_settings, FakeTutorLLMClient(), sessionmaker(bind=db_engine)
    )
    result = registry.execute(
        "grade_and_record_answer",
        {"question_id": question.id, "user_answer": "A"},
        ctx,
    )
    assert result.ok
    body = result.data or {}
    assert body["is_correct"] is True
    assert body["memory"] is not None
    assert body["memory"]["knowledge_point"] == kp
    assert 0.0 <= body["memory"]["mastery_score"] <= 1.0


def test_get_and_update_study_memory_crud(
    db_session: Session,
    test_settings: Settings,
    db_engine,
    seeded: dict[str, object],
) -> None:
    bank = seeded["bank"]
    document = seeded["document"]
    kp = derive_knowledge_point(document.filename, "")
    registry, ctx = _registry_context(
        db_session, test_settings, FakeTutorLLMClient(), sessionmaker(bind=db_engine)
    )

    update = registry.execute(
        "update_study_memory",
        {"bank_id": bank.id, "knowledge_point": kp, "weakness_summary": "传输层概念混淆", "review_after_hours": 12},
        ctx,
    )
    assert update.ok

    listed = registry.execute(
        "get_study_memory",
        {"bank_id": bank.id, "knowledge_point": kp},
        ctx,
    )
    assert listed.ok
    items = (listed.data or {})["items"]
    assert len(items) == 1
    assert items[0]["weakness_summary"] == "传输层概念混淆"
    assert items[0]["mastery_level"] in {lvl.value for lvl in MasteryLevel}


def test_tool_unknown_name_and_invalid_arguments(
    db_session: Session,
    test_settings: Settings,
    db_engine,
) -> None:
    registry, ctx = _registry_context(
        db_session, test_settings, FakeTutorLLMClient(), sessionmaker(bind=db_engine)
    )
    missing = registry.execute("not_a_real_tool", {}, ctx)
    assert not missing.ok
    assert missing.error_code == "UNKNOWN_TOOL"

    bad_bank = registry.execute("get_study_memory", {"bank_id": 99999}, ctx)
    assert not bad_bank.ok
    assert bad_bank.error_code == ErrorCode.BANK_NOT_FOUND.value


def test_study_memory_repository_only_delete(
    db_session: Session,
    test_settings: Settings,
    seeded: dict[str, object],
) -> None:
    bank = seeded["bank"]
    document = seeded["document"]
    kp = derive_knowledge_point(document.filename, "")
    service = StudyMemoryService(db_session, test_settings)
    created = service.update_weakness_summary(
        user_id="default",
        bank_id=bank.id,
        knowledge_point=kp,
        weakness_summary="待删除",
    )
    repo = StudyMemoryRepository(db_session)
    row = repo.lock_by_key("default", bank.id, kp)
    assert row is not None
    repo.delete(row)
    db_session.commit()
    assert repo.lock_by_key("default", bank.id, kp) is None


def test_bank_delete_cascades_study_memories_via_repository(
    db_session: Session,
    test_settings: Settings,
    seeded: dict[str, object],
) -> None:
    bank = seeded["bank"]
    document = seeded["document"]
    kp = derive_knowledge_point(document.filename, "")
    StudyMemoryService(db_session, test_settings).update_weakness_summary(
        user_id="default",
        bank_id=bank.id,
        knowledge_point=kp,
        weakness_summary="随题库删除",
    )
    entity = BankRepository(db_session).get(bank.id)
    assert entity is not None
    BankRepository(db_session).delete(entity)
    db_session.commit()
    memories = db_session.scalars(
        select(StudyMemory).where(StudyMemory.bank_id == bank.id)
    ).all()
    assert memories == []


def test_tool_registry_timeout_structured_error(
    db_session: Session,
    test_settings: Settings,
    db_engine,
) -> None:
    class _SleepIn(BaseModel):
        pass

    class _SleepOut(BaseModel):
        ok: bool

    def _slow_handler(_: _SleepIn, __: ToolContext) -> _SleepOut:
        time.sleep(0.08)
        return _SleepOut(ok=True)

    registry = ToolRegistry()
    registry.register(
        ToolDefinition(
            name="sleepy_tool",
            description="test timeout",
            input_model=_SleepIn,
            handler=_slow_handler,
        )
    )
    settings = test_settings.model_copy(update={"tutor_tool_timeout_seconds": 0.01})
    ctx = ToolContext(session=db_session, settings=settings, user_id="default")
    outcome = registry.execute("sleepy_tool", {}, ctx, timeout_seconds=0.01)
    assert not outcome.ok
    assert outcome.error_code == "TOOL_TIMEOUT"