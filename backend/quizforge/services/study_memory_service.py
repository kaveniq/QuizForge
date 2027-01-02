"""Service layer for structured per-knowledge-point study memories."""

from __future__ import annotations

import logging
from datetime import timedelta

from sqlalchemy.orm import Session

from quizforge.config import Settings, load_settings
from quizforge.domain.enums import MasteryLevel
from quizforge.domain.mastery import (
    MasteryConfig,
    classify_mastery_level,
    compute_next_review_at,
    normalize_knowledge_point,
    update_mastery_state,
)
from quizforge.domain.schemas import Page
from quizforge.domain.tutor_schemas import StudyMemoryResponse
from quizforge.errors import ErrorCode, QuizForgeError
from quizforge.persistence.database import run_with_sqlite_retry
from quizforge.persistence.models import StudyMemory, utc_now
from quizforge.persistence.repositories import BankRepository, StudyMemoryRepository

logger = logging.getLogger(__name__)


def build_mastery_config(settings: Settings) -> MasteryConfig:
    intervals = settings.parsed_review_intervals_hours
    return MasteryConfig(
        initial_score=settings.memory_initial_mastery_score,
        correct_alpha=settings.memory_correct_alpha,
        wrong_alpha=settings.memory_wrong_alpha,
        streak_bonus=settings.memory_streak_bonus,
        developing_threshold=settings.memory_level_developing_threshold,
        proficient_threshold=settings.memory_level_proficient_threshold,
        mastered_threshold=settings.memory_level_mastered_threshold,
        review_intervals_hours=(intervals[0], intervals[1], intervals[2], intervals[3]),
    )


class StudyMemoryService:
    def __init__(self, session: Session, settings: Settings | None = None) -> None:
        self._session = session
        self._settings = load_settings() if settings is None else settings
        self._banks = BankRepository(session)
        self._memories = StudyMemoryRepository(session)
        self._config = build_mastery_config(self._settings)

    def record_practice_result(
        self,
        *,
        user_id: str,
        bank_id: int,
        knowledge_point: str,
        is_correct: bool,
        weakness_note: str | None = None,
    ) -> StudyMemoryResponse:
        normalized_kp = normalize_knowledge_point(knowledge_point)

        def _write() -> StudyMemoryResponse:
            if self._banks.get(bank_id) is None:
                raise QuizForgeError(
                    ErrorCode.BANK_NOT_FOUND, "题库不存在", detail={"bank_id": bank_id}
                )
            now = utc_now()
            memory = self._memories.lock_by_key(user_id, bank_id, normalized_kp)
            update = update_mastery_state(
                current_score=None if memory is None else memory.mastery_score,
                attempt_count=0 if memory is None else memory.attempt_count,
                wrong_count=0 if memory is None else memory.wrong_count,
                consecutive_correct=0 if memory is None else memory.consecutive_correct,
                is_correct=is_correct,
                practiced_at=now,
                config=self._config,
            )
            if memory is None:
                memory = StudyMemory(
                    user_id=user_id,
                    bank_id=bank_id,
                    knowledge_point=normalized_kp,
                    mastery_score=update.mastery_score,
                    mastery_level=update.mastery_level,
                    attempt_count=update.attempt_count,
                    wrong_count=update.wrong_count,
                    consecutive_correct=update.consecutive_correct,
                    weakness_summary=(weakness_note or "").strip(),
                    next_review_at=update.next_review_at,
                    last_practiced_at=update.last_practiced_at,
                    created_at=now,
                    updated_at=now,
                )
                self._memories.create(memory)
            else:
                memory.mastery_score = update.mastery_score
                memory.mastery_level = update.mastery_level
                memory.attempt_count = update.attempt_count
                memory.wrong_count = update.wrong_count
                memory.consecutive_correct = update.consecutive_correct
                memory.next_review_at = update.next_review_at
                memory.last_practiced_at = update.last_practiced_at
                if weakness_note is not None and weakness_note.strip():
                    memory.weakness_summary = weakness_note.strip()
                memory.updated_at = now
                self._memories.update(memory)

            response = StudyMemoryResponse.model_validate(memory)
            self._session.commit()
            return response

        try:
            result = run_with_sqlite_retry(_write, session=self._session)
            logger.info(
                "更新知识点学习记忆",
                extra={
                    "fields": {
                        "bank_id": bank_id,
                        "knowledge_point": normalized_kp,
                        "is_correct": is_correct,
                        "mastery_score": result.mastery_score,
                        "mastery_level": result.mastery_level.value,
                    }
                },
            )
            return result
        except Exception:
            self._session.rollback()
            raise

    def update_weakness_summary(
        self,
        *,
        user_id: str,
        bank_id: int,
        knowledge_point: str,
        weakness_summary: str,
        review_after_hours: int | None = None,
    ) -> StudyMemoryResponse:
        normalized_kp = normalize_knowledge_point(knowledge_point)
        cleaned_summary = weakness_summary.strip()
        if not cleaned_summary:
            raise QuizForgeError(ErrorCode.INVALID_INPUT, "薄弱点总结不能为空")

        def _write() -> StudyMemoryResponse:
            if self._banks.get(bank_id) is None:
                raise QuizForgeError(
                    ErrorCode.BANK_NOT_FOUND, "题库不存在", detail={"bank_id": bank_id}
                )
            now = utc_now()
            memory = self._memories.lock_by_key(user_id, bank_id, normalized_kp)
            if memory is None:
                initial_level = classify_mastery_level(self._config.initial_score, self._config)
                next_review = (
                    now + timedelta(hours=review_after_hours)
                    if review_after_hours is not None
                    else compute_next_review_at(initial_level, now, self._config)
                )
                memory = StudyMemory(
                    user_id=user_id,
                    bank_id=bank_id,
                    knowledge_point=normalized_kp,
                    mastery_score=self._config.initial_score,
                    mastery_level=initial_level,
                    attempt_count=0,
                    wrong_count=0,
                    consecutive_correct=0,
                    weakness_summary=cleaned_summary,
                    next_review_at=next_review,
                    last_practiced_at=None,
                    created_at=now,
                    updated_at=now,
                )
                self._memories.create(memory)
            else:
                memory.weakness_summary = cleaned_summary
                if review_after_hours is not None:
                    memory.next_review_at = now + timedelta(hours=review_after_hours)
                memory.updated_at = now
                self._memories.update(memory)

            response = StudyMemoryResponse.model_validate(memory)
            self._session.commit()
            return response

        try:
            return run_with_sqlite_retry(_write, session=self._session)
        except Exception:
            self._session.rollback()
            raise

    def list_memories(
        self,
        *,
        user_id: str,
        bank_id: int | None = None,
        subject_name: str | None = None,
        knowledge_point: str | None = None,
        mastery_level: MasteryLevel | None = None,
        skip: int = 0,
        limit: int = 20,
    ) -> Page[StudyMemoryResponse]:
        try:
            bank_ids: list[int] | None = None
            if bank_id is not None:
                if self._banks.get(bank_id) is None:
                    raise QuizForgeError(
                        ErrorCode.BANK_NOT_FOUND, "题库不存在", detail={"bank_id": bank_id}
                    )
                bank_ids = [bank_id]
            elif subject_name:
                matched = self._banks.find_by_name_fuzzy(subject_name)
                bank_ids = [bank.id for bank in matched]

            rows, total = self._memories.list_memories(
                user_id=user_id,
                bank_ids=bank_ids,
                knowledge_point=knowledge_point,
                mastery_level=mastery_level,
                skip=skip,
                limit=limit,
            )
            items = [StudyMemoryResponse.model_validate(row) for row in rows]
            return Page[StudyMemoryResponse](items=items, total=total, skip=skip, limit=limit)
        except Exception:
            self._session.rollback()
            raise
