import logging
from typing import Protocol

from sqlalchemy.orm import Session

from quizforge.config import Settings, load_settings
from quizforge.domain.answer_format import BLANK_PLACEHOLDER, UserAnswer, read_answer, read_submission
from quizforge.domain.enums import SUBJECTIVE_TYPES, JudgeMode, JudgeStatus, QuestionType
from quizforge.domain.judge import judge_answer
from quizforge.domain.schemas import AnswerResponse, ExtendedAnswerResponse, OverrideRequest
from quizforge.errors import ErrorCode, QuizForgeError
from quizforge.ingestion.llm_client import OpenAICompatibleClient, SubjectiveVerdict
from quizforge.persistence.database import run_with_sqlite_retry
from quizforge.persistence.models import AnswerRecord, Question
from quizforge.persistence.repositories import AnswerRecordRepository, QuestionRepository

logger = logging.getLogger(__name__)
_EXTENDED_TYPES = SUBJECTIVE_TYPES | {QuestionType.FILL_BLANK}
AnswerResult = ExtendedAnswerResponse | AnswerResponse


class SubjectiveJudge(Protocol):
    def grade_subjective(
        self, stem: str, reference: str, submission: str, key_points: list[str] | None,
    ) -> SubjectiveVerdict: ...


class QuizService:
    def __init__(
        self, session: Session, settings: Settings | None = None,
        llm_client: SubjectiveJudge | None = None,
    ) -> None:
        self._session = session
        self._settings = load_settings() if settings is None else settings
        self._llm_client = OpenAICompatibleClient(self._settings) if llm_client is None else llm_client
        self._questions = QuestionRepository(session)
        self._records = AnswerRecordRepository(session)

    def submit_answer(self, question_id: int, user_answer: UserAnswer) -> AnswerResult:
        try:
            def _write_objective() -> AnswerResult | tuple[Question, AnswerRecord]:
                question = self._questions.lock_for_submission(question_id)
                if question is None:
                    raise QuizForgeError(ErrorCode.QUESTION_NOT_FOUND, "题目不存在")
                self._check_submission(question, user_answer)
                result = judge_answer(question.type, question.answer, user_answer)
                record = AnswerRecord(
                    question_id=question_id,
                    user_answer=result.normalized_user_answer,
                    is_correct=result.is_correct,
                    judge_mode=JudgeMode.RULE,
                    judge_status=JudgeStatus.GRADED,
                )
                if result.blank_results is not None:
                    record.judge_detail_json = {"blank_results": list(result.blank_results)}
                if result.is_correct is None:
                    # The model call can take time. End the transaction so the
                    # request does not hold a SQLite lock while it waits.
                    self._session.expunge(question)
                    self._session.rollback()
                    return question, record
                self._records.create(record)
                response = self._response(question, record)
                self._session.commit()
                return response

            outcome = run_with_sqlite_retry(_write_objective, session=self._session)
            if not isinstance(outcome, tuple):
                return outcome

            question, record = outcome
            self._grade_subjective(question, record)

            def _write_subjective() -> AnswerResult:
                current = self._questions.lock_for_submission(question_id)
                if current is None:
                    raise QuizForgeError(ErrorCode.QUESTION_NOT_FOUND, "题目不存在")
                if current.updated_at != question.updated_at:
                    raise QuizForgeError(ErrorCode.INVALID_INPUT, "题目已订正，请刷新后重新作答")
                persisted = AnswerRecord(
                    question_id=record.question_id,
                    user_answer=record.user_answer,
                    is_correct=record.is_correct,
                    judge_mode=record.judge_mode,
                    judge_status=record.judge_status,
                    judge_feedback=record.judge_feedback,
                    judge_detail_json=record.judge_detail_json,
                )
                self._records.create(persisted)
                response = self._response(current, persisted)
                self._session.commit()
                return response

            return run_with_sqlite_retry(_write_subjective, session=self._session)
        except Exception:
            self._session.rollback()
            raise

    def submit_self_eval(self, record_id: int, is_correct: bool) -> ExtendedAnswerResponse:
        def _write() -> ExtendedAnswerResponse:
            record, question = self._require_gradable_record(record_id)
            if record.judge_mode != JudgeMode.SELF_EVAL or (
                record.judge_status != JudgeStatus.PENDING_SELF_EVAL
                and record.is_correct != is_correct
            ):
                raise QuizForgeError(ErrorCode.INVALID_INPUT, "这条作答当前不能提交自评")
            record.is_correct = is_correct
            record.judge_status = JudgeStatus.GRADED
            response = self._extended_response(question, record)
            self._session.commit()
            return response

        try:
            return run_with_sqlite_retry(_write, session=self._session)
        except Exception:
            self._session.rollback()
            raise

    def override_answer(self, record_id: int, payload: OverrideRequest) -> ExtendedAnswerResponse:
        def _write() -> ExtendedAnswerResponse:
            record, question = self._require_gradable_record(record_id)
            if record.judge_status == JudgeStatus.PENDING_SELF_EVAL or record.is_correct is None:
                raise QuizForgeError(ErrorCode.INVALID_INPUT, "请先完成自评")
            detail = (record.judge_detail_json or {}).copy()
            if payload.revert:
                if record.judge_mode == JudgeMode.MANUAL_OVERRIDE:
                    original = detail.pop("original_is_correct", None)
                    original_mode = detail.pop("original_judge_mode", None)
                    if not isinstance(original, bool) or not isinstance(original_mode, str):
                        raise RuntimeError("改判记录缺少初始结果")
                    record.is_correct = original
                    record.judge_mode = JudgeMode(original_mode)
            else:
                if record.judge_mode != JudgeMode.MANUAL_OVERRIDE:
                    detail["original_is_correct"] = record.is_correct
                    detail["original_judge_mode"] = record.judge_mode or JudgeMode.RULE
                record.is_correct = payload.is_correct
                record.judge_mode = JudgeMode.MANUAL_OVERRIDE
            record.judge_detail_json = detail or None
            response = self._extended_response(question, record)
            self._session.commit()
            return response

        try:
            return run_with_sqlite_retry(_write, session=self._session)
        except Exception:
            self._session.rollback()
            raise

    def _grade_subjective(self, question: Question, record: AnswerRecord) -> None:
        if self._settings.subjective_judge_mode == JudgeMode.AI:
            try:
                verdict = self._llm_client.grade_subjective(
                    question.stem, question.answer, record.user_answer, question.key_points,
                )
                record.is_correct = verdict.is_correct
                record.judge_mode = JudgeMode.AI
                record.judge_feedback = verdict.feedback
                record.judge_detail_json = {"matched_key_points": [
                    point for point in question.key_points or () if point in verdict.matched_key_points
                ]}
                return
            except Exception as error:
                logger.warning("主观题 AI 判题失败，转为自评", extra={"fields": {
                    "question_id": question.id, "exception": type(error).__name__,
                }})
        record.is_correct = None
        record.judge_mode = JudgeMode.SELF_EVAL
        record.judge_status = JudgeStatus.PENDING_SELF_EVAL

    def _require_question(self, question_id: int) -> Question:
        question = self._questions.get(question_id)
        if question is None:
            raise QuizForgeError(ErrorCode.QUESTION_NOT_FOUND, "题目不存在")
        return question

    def _require_gradable_record(self, record_id: int) -> tuple[AnswerRecord, Question]:
        record = self._records.lock_for_grading(record_id)
        if record is None:
            raise QuizForgeError(ErrorCode.INVALID_INPUT, "作答记录不存在", status_code=404)
        question = self._require_question(record.question_id)
        detail = record.judge_detail_json or {}
        was_fill = "blank_results" in detail
        was_subjective = record.judge_mode in {JudgeMode.AI, JudgeMode.SELF_EVAL} or (
            detail.get("original_judge_mode") in (JudgeMode.AI, JudgeMode.SELF_EVAL)
        )
        if not (
            (question.type == QuestionType.FILL_BLANK and was_fill)
            or (question.type in SUBJECTIVE_TYPES and was_subjective)
        ):
            raise QuizForgeError(ErrorCode.INVALID_INPUT, "该题型或原作答格式不支持自评或改判")
        return record, question

    @staticmethod
    def _check_submission(question: Question, submission: UserAnswer) -> None:
        if question.type == QuestionType.FILL_BLANK:
            if not isinstance(submission, list) or len(submission) != question.stem.count(BLANK_PLACEHOLDER):
                raise QuizForgeError(ErrorCode.INVALID_INPUT, "填空题作答须按顺序提供每个空位的答案")
        elif not isinstance(submission, str):
            raise QuizForgeError(ErrorCode.INVALID_INPUT, "该题型须以字符串作答")

    @staticmethod
    def _response(question: Question, record: AnswerRecord) -> AnswerResult:
        if question.type in _EXTENDED_TYPES:
            return QuizService._extended_response(question, record)
        return QuizService._base_response(question, record)

    @staticmethod
    def _base_response(question: Question, record: AnswerRecord) -> AnswerResponse:
        return AnswerResponse(
            record_id=record.id,
            question_id=question.id,
            user_answer=read_submission(question.type, record.user_answer),
            correct_answer=read_answer(question.type, question.answer),
            is_correct=record.is_correct,
            analysis=question.analysis,
            answer_missing=not question.answer.strip(),
        )

    @staticmethod
    def _extended_response(question: Question, record: AnswerRecord) -> ExtendedAnswerResponse:
        detail = record.judge_detail_json or {}
        return ExtendedAnswerResponse.model_validate({
            **QuizService._base_response(question, record).model_dump(),
            "judge_status": record.judge_status or JudgeStatus.GRADED,
            "judge_mode": record.judge_mode or JudgeMode.RULE,
            "judge_feedback": record.judge_feedback,
            "key_points": question.key_points,
            **detail,
        })
