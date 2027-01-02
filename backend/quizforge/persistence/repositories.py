from __future__ import annotations

import builtins
import re
import sqlite3
from collections.abc import Iterable
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock
from time import sleep
from typing import Generic, TypeVar, cast

from pydantic import BaseModel
from sqlalchemy import ColumnElement, Select, func, literal, or_, select, update
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, defer

from quizforge.config import Settings
from quizforge.domain.answer_format import read_answer, read_submission
from quizforge.domain.enums import DocumentStatus, ExtractionFailureStatus, JudgeStatus, QuestionType
from quizforge.domain.schemas import (
    AssetPage, BankResponse, DocumentResponse, IssueFlagListItem, QuestionAsset, QuestionResponse,
    WrongRecord,
)
from quizforge.persistence.database import Base
from quizforge.persistence.models import (
    AnswerRecord, Bank, Document, ExtractionFailureRecord, IssueFlag, Question,
)

Entity = TypeVar("Entity", bound=Base)
BACKUP_RETENTION = 10
BACKUP_NAME = re.compile(r"quizforge-[0-9]{8}-[0-9]{6}\.db")
_backup_lock = Lock()


class CascadeDeletion(BaseModel):
    deleted_documents: int
    deleted_questions: int
    deleted_records: int
    deleted_issues: int
    file_paths: list[str]


class _Repository(Generic[Entity]):
    """Flush writes for the caller's transaction without committing them."""

    model: type[Entity]

    def __init__(self, session: Session) -> None:
        self.session = session

    def get(self, entity_id: int) -> Entity | None:
        return self.session.get(self.model, entity_id)

    def create(self, entity: Entity) -> Entity:
        self.session.add(entity)
        self.session.flush()
        return entity

    def update(self, entity: Entity) -> Entity:
        self.session.flush([entity])
        return entity

    def _delete(self, entity: Entity) -> None:
        self.session.delete(entity)
        self.session.flush()

    def _cascade_details(self, documents: Select[tuple[int]]) -> CascadeDeletion:
        questions = select(Question.id).where(Question.document_id.in_(documents))
        file_paths = list(
            self.session.scalars(
                select(Document.file_path).where(Document.id.in_(documents)).order_by(Document.id)
            )
        )
        return CascadeDeletion(
            deleted_documents=len(file_paths),
            deleted_questions=self.session.scalar(
                select(func.count()).select_from(questions.subquery())
            ) or 0,
            deleted_records=self.session.scalar(
                select(func.count())
                .select_from(AnswerRecord)
                .where(AnswerRecord.question_id.in_(questions))
            ) or 0,
            deleted_issues=self.session.scalar(
                select(func.count()).select_from(IssueFlag).where(IssueFlag.question_id.in_(questions))
            ) or 0,
            file_paths=file_paths,
        )


class BankRepository(_Repository[Bank]):
    model = Bank

    def get_by_name(self, name: str) -> Bank | None:
        return self.session.scalar(select(Bank).where(Bank.name == name).order_by(Bank.id))

    def get_summary(self, bank_id: int) -> BankResponse | None:
        row = self.session.execute(self._summaries().where(Bank.id == bank_id)).mappings().one_or_none()
        return BankResponse.model_validate(row) if row is not None else None

    def list(self, skip: int = 0, limit: int = 20) -> tuple[list[BankResponse], int]:
        total = self.session.scalar(select(func.count()).select_from(Bank)) or 0
        rows = self.session.execute(
            self._summaries().order_by(Bank.created_at.desc(), Bank.id.desc()).offset(skip).limit(limit)
        ).mappings()
        return [BankResponse.model_validate(row) for row in rows], total

    def delete(self, bank: Bank) -> CascadeDeletion:
        details = self._cascade_details(select(Document.id).where(Document.bank_id == bank.id))
        self._delete(bank)
        self.session.expire_all()
        return details

    def _summaries(self) -> Select[tuple[int, str, datetime, datetime, int, int]]:
        document_count = (
            select(func.count()).where(Document.bank_id == Bank.id).correlate(Bank).scalar_subquery()
        )
        question_count = (
            select(func.count())
            .select_from(Question)
            .join(Document, Question.document_id == Document.id)
            .where(Document.bank_id == Bank.id)
            .correlate(Bank)
            .scalar_subquery()
        )
        return select(
            Bank.id, Bank.name, Bank.created_at, Bank.updated_at,
            document_count.label("document_count"), question_count.label("question_count"),
        )


class DocumentRepository(_Repository[Document]):
    model = Document

    def create_for_import(self, bank_id: int, filename: str, file_hash: str) -> Document | None:
        # SQLite starts this as a write, including when the bank is gone or the hash is taken.
        statement = (
            insert(Document)
            .from_select(
                ["bank_id", "filename", "file_hash", "file_path"],
                select(Bank.id, literal(filename), literal(file_hash), literal(""))
                .where(Bank.id == bank_id),
            )
            .on_conflict_do_nothing(index_elements=[Document.file_hash])
            .returning(Document)
        )
        return self.session.scalars(statement).one_or_none()

    def get_by_hash(self, file_hash: str) -> Document | None:
        return self.session.scalar(
            select(Document).where(Document.file_hash == file_hash).order_by(Document.id)
        )

    def _has_canonical_text_expr(self) -> ColumnElement[bool]:
        return func.length(func.trim(func.coalesce(Document.canonical_text, ""), " \t\n\r")) > 0

    def _summary_query(
        self,
    ) -> Select[tuple[int, int, str, DocumentStatus, int, int, int, bool, datetime]]:
        return select(
            Document.id,
            Document.bank_id,
            Document.filename,
            Document.status,
            Document.question_count,
            Document.failed_count,
            Document.duplicate_skipped_count.label("skipped_duplicate_count"),
            self._has_canonical_text_expr().label("has_canonical_text"),
            Document.created_at,
        )

    def list(
        self, bank_id: int, skip: int = 0, limit: int = 20
    ) -> tuple[builtins.list[Document], int]:
        query = select(Document).where(Document.bank_id == bank_id)
        total = self.session.scalar(select(func.count()).select_from(query.subquery())) or 0
        rows = self.session.scalars(
            query.options(defer(Document.canonical_text))
            .order_by(Document.created_at.desc(), Document.id.desc())
            .offset(skip)
            .limit(limit)
        )
        return list(rows), total

    def list_summaries(
        self, bank_id: int, skip: int = 0, limit: int = 20
    ) -> tuple[builtins.list[DocumentResponse], int]:
        base = select(Document.id).where(Document.bank_id == bank_id)
        total = self.session.scalar(select(func.count()).select_from(base.subquery())) or 0
        rows = self.session.execute(
            self._summary_query()
            .where(Document.bank_id == bank_id)
            .order_by(Document.created_at.desc(), Document.id.desc())
            .offset(skip)
            .limit(limit)
        ).mappings()
        return [DocumentResponse.model_validate(row) for row in rows], total

    def get_summary(self, document_id: int) -> DocumentResponse | None:
        row = self.session.execute(
            self._summary_query().where(Document.id == document_id)
        ).mappings().one_or_none()
        return DocumentResponse.model_validate(row) if row is not None else None

    def delete(self, document: Document) -> CascadeDeletion:
        details = self._cascade_details(select(Document.id).where(Document.id == document.id))
        self._delete(document)
        self.session.expire_all()
        return details


class QuestionRepository(_Repository[Question]):
    model = Question

    def get_by_hash(self, document_id: int, digest: str) -> Question | None:
        return self.session.scalar(select(Question).where(
            Question.document_id == document_id, Question.content_hash == digest,
        ))

    def assets(self, bank_id: int | None, document_id: int | None, question_type: QuestionType | None,
               extraction_source: str | None, keyword: str | None, wrong_only: bool,
               offset: int, limit: int) -> AssetPage:
        query = self._details()
        for field, value in ((Document.bank_id, bank_id), (Question.document_id, document_id),
                             (Question.type, question_type), (Question.extraction_source, extraction_source)):
            if value is not None:
                query = query.where(field == value)
        if keyword:
            query = query.where(Question.stem.contains(keyword, autoescape=True))
        if wrong_only:
            latest = (select(AnswerRecord.is_correct).where(AnswerRecord.question_id == Question.id,
                      AnswerRecord.is_correct.is_not(None),
                      or_(AnswerRecord.judge_status.is_(None), AnswerRecord.judge_status == JudgeStatus.GRADED))
                      .order_by(AnswerRecord.answered_at.desc(), AnswerRecord.id.desc()).limit(1)
                      .correlate(Question).scalar_subquery())
            query = query.where(latest.is_(False))
        total = self.session.scalar(select(func.count()).select_from(query.subquery())) or 0
        rows = self.session.execute(query.order_by(Question.document_id, Question.order_index)
                                    .offset(offset).limit(limit)).mappings()
        items = [QuestionAsset.model_validate({**row, "answer": read_answer(row["type"], row["answer"])})
                 for row in rows]
        return AssetPage(items=items, total=total, offset=offset, limit=limit)

    def lock_for_submission(self, question_id: int) -> Question | None:
        self.session.execute(
            update(Question).where(Question.id == question_id)
            .values(updated_at=Question.updated_at)
        )
        return self.get(question_id)

    def create_many(self, questions: Iterable[Question]) -> None:
        self.session.add_all(questions)
        self.session.flush()

    def next_order_index(self, document_id: int) -> int:
        last = self.session.scalar(
            select(func.max(Question.order_index)).where(Question.document_id == document_id)
        )
        return (last or 0) + 1

    def get_detail(self, question_id: int) -> QuestionResponse | None:
        row = self.session.execute(
            self._details().where(Question.id == question_id)
        ).mappings().one_or_none()
        if row is None:
            return None
        return QuestionResponse.model_validate({
            **row, "answer": read_answer(row["type"], row["answer"]),
        })

    def list_stems(self, document_id: int) -> list[tuple[QuestionType, str]]:
        rows = self.session.execute(
            select(Question.type, Question.stem).where(Question.document_id == document_id)
        )
        return [(question_type, stem) for question_type, stem in rows]

    def list(
        self, bank_id: int | None = None, document_id: int | None = None,
        skip: int = 0, limit: int = 20,
    ) -> tuple[list[QuestionResponse], int]:
        query = self._details()
        if bank_id is not None:
            query = query.where(Document.bank_id == bank_id)
        if document_id is not None:
            query = query.where(Question.document_id == document_id)
        total = self.session.scalar(select(func.count()).select_from(query.subquery())) or 0
        rows = self.session.execute(
            query.order_by(Question.document_id, Question.order_index).offset(skip).limit(limit)
        ).mappings()
        return [QuestionResponse.model_validate({
            **row, "answer": read_answer(row["type"], row["answer"]),
        }) for row in rows], total

    def delete(self, question: Question) -> None:
        self._delete(question)
        self.session.expire_all()

    def _details(self) -> Select[tuple[object, ...]]:
        return select(
            Question.__table__, Document.bank_id, Document.filename.label("source_filename")
        ).join(Document, Document.id == Question.document_id)


class ExtractionFailureRepository(_Repository[ExtractionFailureRecord]):
    model = ExtractionFailureRecord

    def create_many(self, failures: Iterable[ExtractionFailureRecord]) -> None:
        self.session.add_all(failures)
        self.session.flush()

    def counts(self, document_ids: Iterable[int]) -> dict[int, tuple[int, int]]:
        rows = self.session.execute(
            select(
                ExtractionFailureRecord.document_id,
                func.count(),
                func.count(ExtractionFailureRecord.recovered_question_id),
            ).where(ExtractionFailureRecord.document_id.in_(document_ids))
            .group_by(ExtractionFailureRecord.document_id)
        )
        return {document_id: (total, recovered) for document_id, total, recovered in rows}

    def list(
        self,
        document_id: int,
        skip: int,
        limit: int,
        status: ExtractionFailureStatus | None = None,
    ) -> list[ExtractionFailureRecord]:
        query = select(ExtractionFailureRecord).where(
            ExtractionFailureRecord.document_id == document_id
        )
        if status is ExtractionFailureStatus.PENDING:
            query = query.where(ExtractionFailureRecord.recovered_question_id.is_(None))
        elif status is ExtractionFailureStatus.RECOVERED:
            query = query.where(ExtractionFailureRecord.recovered_question_id.is_not(None))
        return list(self.session.scalars(
            query.order_by(ExtractionFailureRecord.id)
            .offset(skip)
            .limit(limit)
        ))

    def list_ids(self, document_id: int) -> builtins.list[int]:
        return list(self.session.scalars(
            select(ExtractionFailureRecord.id)
            .where(ExtractionFailureRecord.document_id == document_id)
            .order_by(ExtractionFailureRecord.id)
        ))

    def count_retryable(self, document_id: int) -> int:
        excerpts = self.session.scalars(select(ExtractionFailureRecord.source_excerpt).where(
            ExtractionFailureRecord.document_id == document_id,
            ExtractionFailureRecord.recovered_question_id.is_(None),
            ExtractionFailureRecord.source_excerpt.is_not(None),
        ))
        return sum(1 for excerpt in excerpts if excerpt and excerpt.strip())

    def lock_for_recovery(
        self, document_id: int, failure_id: int,
    ) -> ExtractionFailureRecord | None:
        scope = (
            (ExtractionFailureRecord.document_id == document_id)
            & (ExtractionFailureRecord.id == failure_id)
        )
        # A write as the transaction's first statement takes SQLite's writer lock
        # before reading either the current recovery or the next question position.
        self.session.execute(
            update(ExtractionFailureRecord)
            .where(scope, ExtractionFailureRecord.recovered_question_id.is_(None))
            .values(recovered_question_id=None)
        )
        return self.session.scalar(
            select(ExtractionFailureRecord).where(scope).execution_options(populate_existing=True)
        )


class AnswerRecordRepository(_Repository[AnswerRecord]):
    model = AnswerRecord

    def lock_for_grading(self, record_id: int) -> AnswerRecord | None:
        self.session.execute(
            update(AnswerRecord).where(AnswerRecord.id == record_id)
            .values(judge_status=AnswerRecord.judge_status)
        )
        return self.get(record_id)

    def list_for_question(
        self, question_id: int, skip: int = 0, limit: int = 20
    ) -> tuple[list[AnswerRecord], int]:
        query = select(AnswerRecord).where(AnswerRecord.question_id == question_id)
        total = self.session.scalar(select(func.count()).select_from(query.subquery())) or 0
        rows = self.session.scalars(
            query.order_by(AnswerRecord.answered_at.desc(), AnswerRecord.id.desc())
            .offset(skip)
            .limit(limit)
        )
        return list(rows), total

    def list_wrong(
        self, bank_id: int | None = None, skip: int = 0, limit: int = 20
    ) -> tuple[list[WrongRecord], int]:
        ranked_answers = select(
            AnswerRecord.id,
            AnswerRecord.question_id,
            AnswerRecord.user_answer,
            AnswerRecord.is_correct,
            AnswerRecord.answered_at,
            AnswerRecord.judge_detail_json,
            func.row_number().over(
                partition_by=AnswerRecord.question_id,
                order_by=(AnswerRecord.answered_at.desc(), AnswerRecord.id.desc()),
            ).label("position"),
        ).join(Question, Question.id == AnswerRecord.question_id).where(
            AnswerRecord.is_correct.is_not(None),
            or_(AnswerRecord.judge_status.is_(None), AnswerRecord.judge_status == JudgeStatus.GRADED),
        )
        if bank_id is not None:
            ranked_answers = ranked_answers.join(Document, Document.id == Question.document_id).where(
                Document.bank_id == bank_id
            )
        ranked = ranked_answers.subquery()
        latest_wrong = select(
            Question.id.label("question_id"), Question.order_index, Question.question_no,
            Question.type, Question.stem, ranked.c.user_answer,
            Question.answer.label("correct_answer"), ranked.c.answered_at, ranked.c.judge_detail_json,
        ).join(ranked, ranked.c.question_id == Question.id).where(
            ranked.c.position == 1, ranked.c.is_correct.is_(False)
        )
        total = self.session.scalar(select(func.count()).select_from(latest_wrong.subquery())) or 0
        rows = self.session.execute(
            latest_wrong.order_by(ranked.c.answered_at.desc(), ranked.c.id.desc())
            .offset(skip)
            .limit(limit)
        ).mappings()
        return [WrongRecord.model_validate({
            **row,
            "user_answer": read_submission(QuestionType.FILL_BLANK, row["user_answer"])
            if "blank_results" in (row["judge_detail_json"] or {}) else row["user_answer"],
            "correct_answer": read_answer(row["type"], row["correct_answer"]),
        }) for row in rows], total

    def delete(self, record: AnswerRecord) -> None:
        self._delete(record)


class IssueFlagRepository(_Repository[IssueFlag]):
    model = IssueFlag

    def list(self, skip: int = 0, limit: int = 20) -> tuple[list[IssueFlagListItem], int]:
        total = self.session.scalar(select(func.count()).select_from(IssueFlag)) or 0
        rows = self.session.execute(
            select(
                IssueFlag.id, IssueFlag.question_id, IssueFlag.note, IssueFlag.created_at,
                Document.bank_id, Bank.name.label("bank_name"),
                func.substr(Question.stem, 1, 60).label("stem_excerpt"),
            )
            .join(Question, Question.id == IssueFlag.question_id)
            .join(Document, Document.id == Question.document_id)
            .join(Bank, Bank.id == Document.bank_id)
            .order_by(IssueFlag.created_at.desc(), IssueFlag.id.desc())
            .offset(skip)
            .limit(limit)
        ).mappings()
        return [IssueFlagListItem.model_validate(row) for row in rows], total

    def delete(self, issue: IssueFlag) -> None:
        self._delete(issue)


def backup_database(engine: Engine, settings: Settings) -> Path:
    """Save a committed SQLite snapshot and prune managed backups."""
    directory = settings.backups_dir
    directory.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=directory, suffix=".tmp", delete=False) as temporary:
        temporary_path = Path(temporary.name)

    try:
        with _backup_lock:
            with closing(engine.raw_connection()) as source:
                source_connection = cast(sqlite3.Connection, source.driver_connection)
                with closing(sqlite3.connect(temporary_path)) as destination:
                    source_connection.backup(destination)

            while True:
                now = datetime.now(UTC)
                backup_path = directory / f"quizforge-{now:%Y%m%d-%H%M%S}.db"
                if not backup_path.exists():
                    break
                sleep(1 - now.microsecond / 1_000_000)
            temporary_path.replace(backup_path)
            backups = sorted(
                path for path in directory.iterdir() if BACKUP_NAME.fullmatch(path.name) and path.is_file()
            )
            for obsolete in backups[:-BACKUP_RETENTION]:
                obsolete.unlink(missing_ok=True)
            return backup_path
    finally:
        temporary_path.unlink(missing_ok=True)
