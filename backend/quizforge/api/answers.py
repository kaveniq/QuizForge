from typing import Annotated

from fastapi import APIRouter, Depends, status

from quizforge.api.deps import DbDependency, SettingsDependency
from quizforge.domain.schemas import AnswerRequest, ExtendedAnswerResponse, OverrideRequest, SelfEvalRequest
from quizforge.services.quiz_service import AnswerResult, QuizService

router = APIRouter(prefix="/api/v1/answers", tags=["answers"])


def get_quiz_service(db: DbDependency, settings: SettingsDependency) -> QuizService:
    return QuizService(db, settings)


QuizServiceDependency = Annotated[QuizService, Depends(get_quiz_service)]


@router.post("", status_code=status.HTTP_200_OK, response_model=AnswerResult)
def submit_answer(body: AnswerRequest, service: QuizServiceDependency) -> AnswerResult:
    return service.submit_answer(question_id=body.question_id, user_answer=body.user_answer)


@router.patch("/{record_id}/self-eval")
def submit_self_eval(
    record_id: int, body: SelfEvalRequest, service: QuizServiceDependency,
) -> ExtendedAnswerResponse:
    return service.submit_self_eval(record_id, body.is_correct)


@router.patch("/{record_id}/override")
def override_answer(
    record_id: int, body: OverrideRequest, service: QuizServiceDependency,
) -> ExtendedAnswerResponse:
    return service.override_answer(record_id, body)
