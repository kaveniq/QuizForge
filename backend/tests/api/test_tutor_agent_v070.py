"""v0.7.0 independent QA: AI tutor agent loop, REST sessions/memories, E2E mock flow."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from quizforge.ingestion.llm_client import LLMChatResponse, LLMToolCall
from tests.tutor_v070_helpers import (
    FakeTutorLLMClient,
    make_tool_response,
    make_variant_payload,
    seed_computer_network_bank,
)


@pytest.fixture
def seeded(db_session: Session) -> dict[str, object]:
    return seed_computer_network_bank(db_session)


def test_tutor_chat_e2e_wrong_question_drill_flow(
    tutor_client: TestClient,
    fake_tutor_llm: FakeTutorLLMClient,
    seeded: dict[str, object],
) -> None:
    bank = seeded["bank"]
    kp = seeded["knowledge_point"]
    qid = seeded["questions"][0].id
    variant_payload = make_variant_payload(source_question_id=qid)

    fake_tutor_llm.responses.extend(
        [
            LLMChatResponse(
                content="",
                tool_calls=[
                    LLMToolCall(
                        id="c1",
                        name="get_wrong_question_stats",
                        arguments='{"subject_name": "计网", "top_k": 5}',
                    ),
                    LLMToolCall(
                        id="c2",
                        name="get_study_memory",
                        arguments=f'{{"bank_id": {bank.id}, "knowledge_point": "{kp}"}}',
                    ),
                ],
            ),
            make_tool_response(
                "search_questions",
                {"bank_id": bank.id, "knowledge_point": kp, "wrong_only": True, "limit": 3},
                call_id="c3",
            ),
            make_tool_response(
                "generate_variant_questions",
                {
                    "bank_id": bank.id,
                    "knowledge_point": kp,
                    "source_question_ids": [qid],
                    "count": 1,
                },
                call_id="c4",
            ),
            LLMChatResponse(
                content="",
                tool_calls=[
                    LLMToolCall(
                        id="v1",
                        name="submit_variant_questions",
                        arguments=variant_payload,
                    )
                ],
            ),
            LLMChatResponse(content="已根据你的错题生成变式题，请先作答第一题。", tool_calls=[]),
        ]
    )

    first = tutor_client.post(
        "/api/v1/tutor/chat",
        json={"message": "我下周考计网，帮我按错题突击一下", "bank_id": bank.id},
    )
    assert first.status_code == 200, first.text
    body = first.json()
    session_id = body["session_id"]
    assert body["bank_id"] == bank.id
    assert len(body["generated_questions"]) >= 1
    assert any(item["success"] for item in body["tool_trace"])
    assert body["steps_used"] >= 1
    assert body["stopped_by_max_steps"] is False

    fake_tutor_llm.responses.append(
        make_tool_response(
            "grade_and_record_answer",
            {"question_id": qid, "user_answer": "A"},
            call_id="c5",
        )
    )
    fake_tutor_llm.responses.append(
        LLMChatResponse(content="很棒，这道 TCP 分层题你已答对，掌握度已更新。", tool_calls=[])
    )

    second = tutor_client.post(
        "/api/v1/tutor/chat",
        json={"message": "我选 A", "session_id": session_id, "bank_id": bank.id},
    )
    assert second.status_code == 200
    assert second.json()["session_id"] == session_id
    assert any(
        trace["tool_name"] == "grade_and_record_answer" and trace["success"]
        for trace in second.json()["tool_trace"]
    )

    memories = tutor_client.get("/api/v1/tutor/memories", params={"bank_id": bank.id})
    assert memories.status_code == 200
    assert memories.json()["total"] >= 1


def test_tutor_max_steps_truncation(
    tutor_client: TestClient,
    tutor_app,
    fake_tutor_llm: FakeTutorLLMClient,
    seeded: dict[str, object],
) -> None:
    tutor_app.state.settings = tutor_app.state.settings.model_copy(update={"tutor_max_steps": 2})
    bank = seeded["bank"]
    fake_tutor_llm.responses.extend(
        [
            make_tool_response("get_wrong_question_stats", {"bank_id": bank.id}, call_id="s1"),
            make_tool_response("search_questions", {"bank_id": bank.id, "limit": 1}, call_id="s2"),
            make_tool_response("get_study_memory", {"bank_id": bank.id}, call_id="s3"),
        ]
    )
    response = tutor_client.post(
        "/api/v1/tutor/chat",
        json={"message": "继续突击", "bank_id": bank.id},
    )
    body = response.json()
    assert body["stopped_by_max_steps"] is True
    assert body["steps_used"] == 2


def test_tutor_tool_failure_self_recovery_no_500(
    tutor_client: TestClient,
    fake_tutor_llm: FakeTutorLLMClient,
    seeded: dict[str, object],
) -> None:
    bank = seeded["bank"]
    fake_tutor_llm.responses.extend(
        [
            make_tool_response("search_questions", {"bank_id": 999_999}, call_id="bad"),
            LLMChatResponse(content="刚才题库参数有误，我已调整为你的计网题库继续分析。", tool_calls=[]),
        ]
    )
    response = tutor_client.post(
        "/api/v1/tutor/chat",
        json={"message": "帮我查题", "bank_id": bank.id},
    )
    assert response.status_code == 200
    trace = response.json()["tool_trace"]
    assert any(not item["success"] for item in trace)


def test_tutor_sessions_list_get_delete(
    tutor_client: TestClient,
    fake_tutor_llm: FakeTutorLLMClient,
    seeded: dict[str, object],
) -> None:
    bank = seeded["bank"]
    fake_tutor_llm.responses.append(LLMChatResponse(content="会话已建立。", tool_calls=[]))
    created = tutor_client.post(
        "/api/v1/tutor/chat",
        json={"message": "你好", "bank_id": bank.id},
    )
    session_id = created.json()["session_id"]

    listed = tutor_client.get("/api/v1/tutor/sessions", params={"bank_id": bank.id})
    assert listed.status_code == 200
    assert listed.json()["total"] >= 1

    detail = tutor_client.get(f"/api/v1/tutor/sessions/{session_id}")
    assert detail.status_code == 200
    assert len(detail.json()["messages"]) >= 1

    deleted = tutor_client.delete(f"/api/v1/tutor/sessions/{session_id}")
    assert deleted.status_code == 200
    assert deleted.json()["deleted"] is True

    missing = tutor_client.get(f"/api/v1/tutor/sessions/{session_id}")
    assert missing.status_code == 404