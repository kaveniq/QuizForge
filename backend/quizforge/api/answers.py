from typing import Annotated

from fastapi import APIRouter, Depends, status

from quizforge.api.deps import DbDependency
from quizforge.domain.schemas import AnswerRequest, AnswerResponse
from quizforge.services.quiz_service import QuizService

router = APIRouter(prefix="/api/v1/answers", tags=["answers"])


def get_quiz_service(db: DbDependency) -> QuizService:
    return QuizService(db)


QuizServiceDependency = Annotated[QuizService, Depends(get_quiz_service)]


@router.post("", status_code=status.HTTP_200_OK, response_model=AnswerResponse)
def submit_answer(body: AnswerRequest, service: QuizServiceDependency) -> AnswerResponse:
    return service.submit_answer(question_id=body.question_id, user_answer=body.user_answer)
