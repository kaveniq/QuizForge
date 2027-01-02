import logging

from sqlalchemy.orm import Session

from quizforge.domain.answer_format import read_answer, store_answer
from quizforge.domain.enums import QuestionType
from quizforge.domain.schemas import AssetPage, Page, QuestionPatch, QuestionResponse
from quizforge.domain.validators import resolve_review_status, validate_question_or_raise
from quizforge.errors import ErrorCode, QuizForgeError
from quizforge.persistence.database import run_with_sqlite_retry
from quizforge.persistence.models import utc_now
from quizforge.persistence.repositories import QuestionRepository

logger = logging.getLogger(__name__)

QuestionDetailResponse = QuestionResponse
QuestionListResponse = Page[QuestionResponse]
QuestionUpdateRequest = QuestionPatch


def _question_not_found(question_id: int) -> QuizForgeError:
    return QuizForgeError(
        ErrorCode.QUESTION_NOT_FOUND, "题目不存在", detail={"question_id": question_id}
    )


class QuestionService:
    def __init__(self, session: Session) -> None:
        self._session = session
        self._questions = QuestionRepository(session)

    def list_assets(self, bank_id: int | None, document_id: int | None, question_type: QuestionType | None,
                    extraction_source: str | None, keyword: str | None, wrong_only: bool,
                    offset: int, limit: int) -> AssetPage:
        try:
            return self._questions.assets(bank_id, document_id, question_type, extraction_source,
                                         keyword, wrong_only, offset, limit)
        except Exception:
            self._session.rollback()
            raise

    def list_questions(
        self,
        bank_id: int | None = None,
        document_id: int | None = None,
        skip: int = 0,
        limit: int = 20,
    ) -> QuestionListResponse:
        try:
            items, total = self._questions.list(
                bank_id=bank_id, document_id=document_id, skip=skip, limit=limit
            )
            return QuestionListResponse(items=items, total=total, skip=skip, limit=limit)
        except Exception:
            self._session.rollback()
            raise

    def get_question(self, question_id: int) -> QuestionDetailResponse:
        try:
            return self._get_detail(question_id)
        except Exception:
            self._session.rollback()
            raise

    def update_question(
        self, question_id: int, payload: QuestionUpdateRequest
    ) -> QuestionDetailResponse:
        def _write() -> QuestionDetailResponse:
            question = self._questions.lock_for_submission(question_id)
            if question is None:
                raise _question_not_found(question_id)

            question_type = question.type if payload.type is None else payload.type
            stem = question.stem if payload.stem is None else payload.stem
            options = (
                question.options
                if payload.options is None
                else [option.model_dump() for option in payload.options]
            )
            answer = read_answer(question.type, question.answer) if payload.answer is None else payload.answer
            analysis = question.analysis if payload.analysis is None else payload.analysis
            key_points = (
                payload.key_points if "key_points" in payload.model_fields_set else question.key_points
            )

            try:
                validate_question_or_raise(
                    {
                        "type": question_type,
                        "stem": stem,
                        "options": options,
                        "answer": answer,
                        "analysis": analysis,
                        "key_points": key_points,
                    }
                )
            except QuizForgeError as error:
                logger.warning(
                    "题目订正未通过校验",
                    extra={
                        "fields": {
                            "question_id": question_id,
                            "order_index": question.order_index,
                            "validation": error.detail,
                        }
                    },
                )
                raise

            question.type = QuestionType(question_type)
            question.stem = stem
            question.options = options
            question.answer = store_answer(answer)
            question.analysis = analysis
            question.key_points = key_points
            question.review_status = resolve_review_status(answer, edited=True)
            question.updated_at = utc_now()
            self._questions.update(question)
            detail = self._get_detail(question_id)
            self._session.commit()
            return detail

        try:
            return run_with_sqlite_retry(_write, session=self._session)
        except Exception:
            self._session.rollback()
            raise

    def _get_detail(self, question_id: int) -> QuestionDetailResponse:
        detail = self._questions.get_detail(question_id)
        if detail is None:
            raise _question_not_found(question_id)
        return detail
