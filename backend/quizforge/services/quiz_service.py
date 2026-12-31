from sqlalchemy.orm import Session

from quizforge.domain.enums import QuestionType
from quizforge.domain.judge import judge_answer
from quizforge.domain.schemas import AnswerResponse
from quizforge.errors import ErrorCode, QuizForgeError
from quizforge.persistence.models import AnswerRecord
from quizforge.persistence.repositories import AnswerRecordRepository, QuestionRepository


class QuizService:
    def __init__(self, session: Session) -> None:
        self._session = session
        self._questions = QuestionRepository(session)
        self._records = AnswerRecordRepository(session)

    def submit_answer(self, question_id: int, user_answer: str) -> AnswerResponse:
        try:
            question = self._questions.get(question_id)
            if question is None:
                raise QuizForgeError(ErrorCode.QUESTION_NOT_FOUND, "题目不存在")

            result = judge_answer(
                question_type=QuestionType(question.type),
                correct_answer=question.answer,
                user_answer=user_answer,
            )
            record = self._records.create(
                AnswerRecord(
                    question_id=question_id,
                    user_answer=result.normalized_user_answer,
                    is_correct=result.is_correct,
                )
            )
            response = AnswerResponse(
                record_id=record.id,
                question_id=question_id,
                user_answer=result.normalized_user_answer,
                correct_answer=question.answer,
                is_correct=result.is_correct,
                analysis=question.analysis,
                answer_missing=result.answer_missing,
            )
            self._session.commit()
        except Exception:
            self._session.rollback()
            raise

        return response
