"""REST API endpoints for the AI Tutor Agent and per-knowledge-point study memories."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query, status

from quizforge.api.deps import (
    CurrentUserDependency,
    DbDependency,
    SessionFactoryDependency,
    SettingsDependency,
    TutorLLMClientDependency,
)
from quizforge.domain.enums import MasteryLevel
from quizforge.domain.schemas import Page
from quizforge.domain.tutor_schemas import (
    StudyMemoryResponse,
    TutorChatRequest,
    TutorChatResponse,
    TutorSessionDeleteResponse,
    TutorSessionDetail,
    TutorSessionSummary,
)
from quizforge.services.study_memory_service import StudyMemoryService
from quizforge.services.tutor_agent_service import TutorAgentService

router = APIRouter(prefix="/api/v1/tutor", tags=["tutor"])


def get_tutor_agent_service(
    db: DbDependency,
    settings: SettingsDependency,
    session_factory: SessionFactoryDependency,
    llm_client: TutorLLMClientDependency,
) -> TutorAgentService:
    return TutorAgentService(
        db,
        settings,
        llm_client=llm_client,
        session_factory=session_factory,
    )


def get_study_memory_service(
    db: DbDependency,
    settings: SettingsDependency,
) -> StudyMemoryService:
    return StudyMemoryService(db, settings)


TutorAgentServiceDependency = Annotated[TutorAgentService, Depends(get_tutor_agent_service)]
StudyMemoryServiceDependency = Annotated[StudyMemoryService, Depends(get_study_memory_service)]


@router.post("/chat", status_code=status.HTTP_200_OK, response_model=TutorChatResponse)
def tutor_chat(
    body: TutorChatRequest,
    user_id: CurrentUserDependency,
    service: TutorAgentServiceDependency,
) -> TutorChatResponse:
    return service.chat(body, user_id=user_id)


@router.get("/sessions", response_model=Page[TutorSessionSummary])
def list_tutor_sessions(
    user_id: CurrentUserDependency,
    service: TutorAgentServiceDependency,
    bank_id: int | None = None,
    skip: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100),
) -> Page[TutorSessionSummary]:
    return service.list_sessions(user_id=user_id, bank_id=bank_id, skip=skip, limit=limit)


@router.get("/sessions/{session_id}", response_model=TutorSessionDetail)
def get_tutor_session(
    session_id: str,
    user_id: CurrentUserDependency,
    service: TutorAgentServiceDependency,
) -> TutorSessionDetail:
    return service.get_session(session_id, user_id=user_id)


@router.delete("/sessions/{session_id}", response_model=TutorSessionDeleteResponse)
def delete_tutor_session(
    session_id: str,
    user_id: CurrentUserDependency,
    service: TutorAgentServiceDependency,
) -> TutorSessionDeleteResponse:
    return service.delete_session(session_id, user_id=user_id)


@router.get("/memories", response_model=Page[StudyMemoryResponse])
def list_study_memories(
    user_id: CurrentUserDependency,
    service: StudyMemoryServiceDependency,
    bank_id: int | None = None,
    subject_name: str | None = None,
    knowledge_point: str | None = None,
    mastery_level: MasteryLevel | None = None,
    skip: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100),
) -> Page[StudyMemoryResponse]:
    return service.list_memories(
        user_id=user_id,
        bank_id=bank_id,
        subject_name=subject_name,
        knowledge_point=knowledge_point,
        mastery_level=mastery_level,
        skip=skip,
        limit=limit,
    )
