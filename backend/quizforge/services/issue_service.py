from __future__ import annotations

import logging

from sqlalchemy.orm import Session

from quizforge.domain.schemas import IssueFlagDeleteResponse, IssueFlagListItem, IssueFlagResponse, Page
from quizforge.errors import ErrorCode, QuizForgeError
from quizforge.persistence.models import IssueFlag
from quizforge.persistence.repositories import IssueFlagRepository, QuestionRepository

logger = logging.getLogger(__name__)

_NOTE_MAX_LENGTH = 200


class IssueService:
    def __init__(self, session: Session) -> None:
        self._session = session
        self._issues = IssueFlagRepository(session)
        self._questions = QuestionRepository(session)

    def create_issue(self, question_id: int, note: str = "") -> IssueFlagResponse:
        if len(note) > _NOTE_MAX_LENGTH:
            raise QuizForgeError(ErrorCode.INVALID_INPUT, "备注长度不能超过200字符")
        if self._questions.get(question_id) is None:
            raise QuizForgeError(ErrorCode.QUESTION_NOT_FOUND, "题目不存在")
        try:
            issue = self._issues.create(IssueFlag(question_id=question_id, note=note))
            self._session.commit()
            logger.info("创建异常标记", extra={"issue_id": issue.id, "question_id": question_id})
            return IssueFlagResponse.model_validate(issue)
        except Exception:
            self._session.rollback()
            raise

    def list_issues(self, skip: int = 0, limit: int = 20) -> Page[IssueFlagListItem]:
        items, total = self._issues.list(skip=skip, limit=limit)
        return Page[IssueFlagListItem](items=items, total=total, skip=skip, limit=limit)

    def delete_issue(self, issue_id: int) -> IssueFlagDeleteResponse:
        issue = self._issues.get(issue_id)
        if issue is None:
            raise QuizForgeError(ErrorCode.ISSUE_NOT_FOUND, "标记不存在")
        try:
            self._issues.delete(issue)
            self._session.commit()
            logger.info("删除异常标记", extra={"issue_id": issue_id})
            return IssueFlagDeleteResponse(deleted=True)
        except Exception:
            self._session.rollback()
            raise