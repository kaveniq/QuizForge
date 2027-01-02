from collections.abc import Iterable
from dataclasses import dataclass
from threading import Lock

from pydantic import JsonValue
from sqlalchemy import ColumnElement, func, select, update
from sqlalchemy.orm import Session, sessionmaker

from quizforge.domain.answer_format import store_answer
from quizforge.domain.enums import DocumentStatus, QuestionType, ReviewStatus
from quizforge.domain.schemas import ImportJobSummary
from quizforge.domain.validators import resolve_review_status
from quizforge.errors import ErrorCode, QuizForgeError
from quizforge.persistence.database import run_with_sqlite_retry
from quizforge.persistence.models import Document, ExtractionFailureRecord, ImportJob, Question, utc_now
from quizforge.pipeline.contracts import ChunkResult, NormalizeReport


@dataclass(frozen=True)
class _PreparedQuestion:
    question_no: str
    type: QuestionType
    stem: str
    answer: str
    options: list[dict[str, str]]
    analysis: str
    key_points: list[str] | None
    review_status: ReviewStatus
    source_excerpt: str
    extraction_source: str
    content_hash: str


@dataclass(frozen=True)
class _PreparedFailure:
    reason: str
    excerpt: str
    source_excerpt: str
    recognized: dict[str, JsonValue] | None


def _prepare_chunk(result: ChunkResult) -> tuple[list[_PreparedQuestion], list[_PreparedFailure], int]:
    # Perform pure-Python deduplication and serialization outside the SQLite write lock.
    seen_hashes: set[str] = set()
    questions: list[_PreparedQuestion] = []
    intra_duplicates = result.skipped_duplicate_count
    for item in result.questions:
        if item.content_hash in seen_hashes:
            intra_duplicates += 1
            continue
        seen_hashes.add(item.content_hash)
        q = item.candidate
        questions.append(_PreparedQuestion(
            question_no=q.question_no,
            type=q.type,
            stem=q.stem,
            answer=store_answer(q.answer),
            options=[opt.model_dump() for opt in q.options],
            analysis=q.analysis,
            key_points=q.key_points,
            review_status=resolve_review_status(q.answer, edited=False),
            source_excerpt=item.source_excerpt,
            extraction_source=item.extraction_source,
            content_hash=item.content_hash,
        ))
    failures = [
        _PreparedFailure(
            reason=failure.reason,
            excerpt=failure.source_excerpt[:50],
            source_excerpt=failure.source_excerpt,
            recognized=failure.recognized.model_dump() if failure.recognized else None,
        )
        for failure in result.failures
    ]
    return questions, failures, intra_duplicates


def _has_canonical_text_expr() -> ColumnElement[bool]:
    return func.length(func.trim(func.coalesce(Document.canonical_text, ""), " \t\n\r")) > 0


def _build_job_summary(job: ImportJob, has_canonical_text: bool) -> ImportJobSummary:
    return ImportJobSummary.model_validate(
        {
            "job_id": job.job_id,
            "document_id": job.document_id,
            "status": job.status,
            "stage": job.stage,
            "total_chunks": job.total_chunks,
            "completed_chunks": job.completed_chunks,
            "rule_extracted_count": job.rule_extracted_count,
            "llm_extracted_count": job.llm_extracted_count,
            "created_questions_count": job.created_questions_count,
            "failed_items_count": job.failed_items_count,
            "skipped_duplicate_count": job.skipped_duplicate_count,
            "has_canonical_text": bool(has_canonical_text),
            "error_message": job.error_message,
        }
    )


def latest_jobs(session: Session, document_ids: Iterable[int]) -> dict[int, ImportJobSummary]:
    rows = session.execute(
        select(ImportJob, _has_canonical_text_expr())
        .join(Document, Document.id == ImportJob.document_id)
        .where(ImportJob.document_id.in_(document_ids))
        .order_by(ImportJob.created_at, ImportJob.job_id)
    ).all()
    return {
        job.document_id: _build_job_summary(job, bool(has_canonical_text))
        for job, has_canonical_text in rows
    }


def get_job(session: Session, *, job_id: str | None = None, document_id: int | None = None) -> ImportJobSummary:
    if document_id is None:
        row = session.execute(
            select(ImportJob, _has_canonical_text_expr())
            .join(Document, Document.id == ImportJob.document_id)
            .where(ImportJob.job_id == job_id)
        ).one_or_none()
        if row is not None:
            return _build_job_summary(row[0], bool(row[1]))
    else:
        summary = latest_jobs(session, [document_id]).get(document_id)
        if summary:
            return summary
    raise QuizForgeError(ErrorCode.IMPORT_JOB_NOT_FOUND, "未找到文档导入任务")


class JobRemoved(Exception):
    """The owning document was deleted during processing."""


class SQLiteAssetSink:
    def __init__(self, factory: sessionmaker[Session], job_id: str) -> None:
        self.factory = factory
        self.job_id = job_id
        self.counts: dict[int, int] = {}
        self.chunk_lock = Lock()

    def _locked(self, session: Session) -> ImportJob:
        job = session.scalar(update(ImportJob).where(ImportJob.job_id == self.job_id)
                             .values(stage=ImportJob.stage).returning(ImportJob))
        if job is None:
            raise JobRemoved()
        return job

    def progress(self, stage: str, total_chunks: int | None = None) -> None:
        def _write() -> None:
            with self.factory.begin() as session:
                job = self._locked(session)
                job.stage, job.status = stage, "running"
                if total_chunks is not None:
                    job.total_chunks = total_chunks

        run_with_sqlite_retry(_write)

    def save_canonical(self, canonical_text: str, report: NormalizeReport) -> None:
        text_value = canonical_text if canonical_text.strip() else None
        summary_dict = report.to_dict()

        def _write() -> None:
            with self.factory.begin() as session:
                job = self._locked(session)
                document = session.get_one(Document, job.document_id)
                document.canonical_text = text_value
                document.cleaned_at = utc_now()
                document.cleaning_summary = summary_dict

        run_with_sqlite_retry(_write)

    def commit_chunk(self, result: ChunkResult) -> None:
        prepared_questions, prepared_failures, intra_duplicates = _prepare_chunk(result)
        with self.chunk_lock:
            if result.index in self.counts:
                return

            def _write() -> int:
                with self.factory.begin() as session:
                    job = self._locked(session)
                    return self._store(
                        session, job, result.index, prepared_questions, prepared_failures, intra_duplicates,
                    )

            created = run_with_sqlite_retry(_write)
            self.counts[result.index] = created

    def _store(
        self,
        session: Session,
        job: ImportJob,
        chunk_index: int,
        questions: list[_PreparedQuestion],
        failures: list[_PreparedFailure],
        intra_duplicates: int,
    ) -> int:
        document = session.get_one(Document, job.document_id)
        unique: list[_PreparedQuestion] = []
        cross_duplicates = 0
        if questions:
            existing = set(session.scalars(select(Question.content_hash).where(
                Question.document_id == document.id,
                Question.content_hash.in_([item.content_hash for item in questions]),
            )))
            unique = [item for item in questions if item.content_hash not in existing]
            cross_duplicates = len(questions) - len(unique)
        total_duplicates = intra_duplicates + cross_duplicates

        # A later chunk may already be visible. Insert in source order while
        # keeping primary keys (and their answer/issue references) stable.
        first = 1 + sum(n for i, n in self.counts.items() if i < chunk_index)
        if unique:
            suffix = update(Question).where(Question.document_id == document.id)
            session.execute(suffix.where(Question.order_index >= first)
                            .values(order_index=-Question.order_index, updated_at=Question.updated_at))
            session.execute(suffix.where(Question.order_index < 0)
                            .values(order_index=len(unique) - Question.order_index, updated_at=Question.updated_at))
            session.add_all(
                Question(
                    document_id=document.id, import_job_id=job.job_id, order_index=position,
                    question_no=item.question_no, type=item.type, stem=item.stem, answer=item.answer,
                    options=item.options, analysis=item.analysis, key_points=item.key_points,
                    review_status=item.review_status, source_excerpt=item.source_excerpt,
                    extraction_source=item.extraction_source, content_hash=item.content_hash,
                )
                for position, item in enumerate(unique, first)
            )
        if failures:
            report = list(document.extraction_report or [])
            report.extend({"reason": failure.reason, "excerpt": failure.excerpt} for failure in failures)
            document.extraction_report = report
            session.add_all(
                ExtractionFailureRecord(
                    document_id=document.id, reason=failure.reason, excerpt=failure.excerpt,
                    source_excerpt=failure.source_excerpt, recognized=failure.recognized,
                )
                for failure in failures
            )
        job.rule_extracted_count += sum(item.extraction_source == "rule" for item in unique)
        job.llm_extracted_count += sum(item.extraction_source == "llm" for item in unique)
        job.created_questions_count += len(unique)
        job.failed_items_count += len(failures)
        job.skipped_duplicate_count += total_duplicates
        job.completed_chunks += 1
        job.stage = "validate" if job.completed_chunks == job.total_chunks else "extract"
        document.question_count = job.created_questions_count
        document.failed_count = job.failed_items_count
        document.duplicate_skipped_count = job.skipped_duplicate_count
        return len(unique)

    def finish(self, message: str | None = None) -> bool:
        def _write() -> bool:
            with self.factory.begin() as session:
                job = self._locked(session)
                document = session.get_one(Document, job.document_id)
                final_message = message
                if job.created_questions_count == 0:
                    status = DocumentStatus.FAILED
                    final_message = final_message or "未抽取到有效题目"
                elif final_message or job.failed_items_count:
                    status = DocumentStatus.PARTIAL
                else:
                    status = DocumentStatus.SUCCESS
                job.stage, job.status, job.error_message = "finished", status.value, final_message
                document.status, document.error_message = status, final_message
                return bool(job.created_questions_count)

        return run_with_sqlite_retry(_write)
