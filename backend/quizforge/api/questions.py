from typing import Annotated

from fastapi import APIRouter, Depends, Query

from quizforge.api.deps import DbDependency
from quizforge.services.question_service import (
    QuestionDetailResponse,
    QuestionListResponse,
    QuestionService,
    QuestionUpdateRequest,
)

router = APIRouter(prefix="/api/v1/questions", tags=["questions"])


def get_question_service(db: DbDependency) -> QuestionService:
    return QuestionService(db)


QuestionServiceDependency = Annotated[QuestionService, Depends(get_question_service)]


@router.get("", response_model=QuestionListResponse)
def list_questions(
    service: QuestionServiceDependency,
    bank_id: int | None = None,
    document_id: int | None = None,
    skip: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100),
) -> QuestionListResponse:
    return service.list_questions(bank_id=bank_id, document_id=document_id, skip=skip, limit=limit)


@router.get("/{question_id}", response_model=QuestionDetailResponse)
def get_question(question_id: int, service: QuestionServiceDependency) -> QuestionDetailResponse:
    return service.get_question(question_id)


@router.patch("/{question_id}", response_model=QuestionDetailResponse)
def update_question(
    question_id: int, payload: QuestionUpdateRequest, service: QuestionServiceDependency
) -> QuestionDetailResponse:
    return service.update_question(question_id, payload)
