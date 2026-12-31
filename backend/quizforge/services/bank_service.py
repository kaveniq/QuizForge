from __future__ import annotations

import logging

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from quizforge.config import Settings
from quizforge.domain.schemas import BankDeleteResponse, BankResponse, Page
from quizforge.errors import ErrorCode, QuizForgeError
from quizforge.persistence.models import Bank, utc_now
from quizforge.persistence.repositories import BankRepository

logger = logging.getLogger(__name__)

BankListResponse = Page[BankResponse]


class BankService:
    def __init__(self, session: Session, settings: Settings) -> None:
        self._session = session
        self._settings = settings
        self._banks = BankRepository(session)

    def list_banks(self, skip: int = 0, limit: int = 20) -> BankListResponse:
        items, total = self._banks.list(skip=skip, limit=limit)
        return BankListResponse(items=items, total=total, skip=skip, limit=limit)

    def create_bank(self, name: str) -> BankResponse:
        normalized = self._normalize_name(name)
        if self._banks.get_by_name(normalized) is not None:
            raise QuizForgeError(
                ErrorCode.DUPLICATE_BANK_NAME,
                "题库名称已存在",
                detail={"name": normalized},
            )
        bank = Bank(name=normalized)
        try:
            self._banks.create(bank)
            self._session.commit()
        except IntegrityError:
            self._session.rollback()
            raise QuizForgeError(
                ErrorCode.DUPLICATE_BANK_NAME,
                "题库名称已存在",
                detail={"name": normalized},
            ) from None
        summary = self._banks.get_summary(bank.id)
        if summary is None:
            raise QuizForgeError(ErrorCode.INTERNAL_ERROR, "创建题库后读取失败")
        return summary

    def rename_bank(self, bank_id: int, name: str) -> BankResponse:
        bank = self._banks.get(bank_id)
        if bank is None:
            raise QuizForgeError(
                ErrorCode.BANK_NOT_FOUND,
                "题库不存在",
                detail={"bank_id": bank_id},
            )
        normalized = self._normalize_name(name)
        existing = self._banks.get_by_name(normalized)
        if existing is not None and existing.id != bank_id:
            raise QuizForgeError(
                ErrorCode.DUPLICATE_BANK_NAME,
                "题库名称已存在",
                detail={"name": normalized},
            )
        bank.name = normalized
        bank.updated_at = utc_now()
        try:
            self._banks.update(bank)
            self._session.commit()
        except IntegrityError:
            self._session.rollback()
            raise QuizForgeError(
                ErrorCode.DUPLICATE_BANK_NAME,
                "题库名称已存在",
                detail={"name": normalized},
            ) from None
        summary = self._banks.get_summary(bank_id)
        if summary is None:
            raise QuizForgeError(ErrorCode.INTERNAL_ERROR, "更新题库后读取失败")
        return summary

    def delete_bank(self, bank_id: int) -> BankDeleteResponse:
        bank = self._banks.get(bank_id)
        if bank is None:
            raise QuizForgeError(
                ErrorCode.BANK_NOT_FOUND,
                "题库不存在",
                detail={"bank_id": bank_id},
            )
        try:
            cascade = self._banks.delete(bank)
            self._session.commit()
        except Exception:
            self._session.rollback()
            raise
        for file_path in cascade.file_paths:
            self._remove_upload_file(file_path)
        return BankDeleteResponse(
            deleted=True,
            deleted_documents=cascade.deleted_documents,
            deleted_questions=cascade.deleted_questions,
            deleted_records=cascade.deleted_records,
            deleted_issues=cascade.deleted_issues,
        )

    def _normalize_name(self, name: str) -> str:
        normalized = name.strip()
        if not 1 <= len(normalized) <= 50:
            raise QuizForgeError(
                ErrorCode.INVALID_INPUT,
                "题库名称长度须在 1 至 50 个字符之间",
                detail={"name": name},
            )
        return normalized

    def _remove_upload_file(self, relative_path: str) -> None:
        base = self._settings.data_dir.resolve()
        target = (base / relative_path).resolve()
        try:
            target.relative_to(base)
        except ValueError:
            logger.warning(
                "跳过题库删除后的非法上传路径",
                extra={"fields": {"file_path": relative_path}},
            )
            return
        if not target.is_file():
            logger.warning(
                "题库删除后上传文件已不存在",
                extra={"fields": {"file_path": relative_path}},
            )
            return
        target.unlink(missing_ok=True)