from collections.abc import Iterable
from threading import Lock

from sqlalchemy import select, update
from sqlalchemy.orm import Session, sessionmaker

from quizforge.domain.answer_format import store_answer
from quizforge.domain.enums import DocumentStatus
from quizforge.domain.schemas import ImportJobSummary
from quizforge.domain.validators import resolve_review_status
from quizforge.errors import ErrorCode, QuizForgeError
from quizforge.persistence.models import Document, ExtractionFailureRecord, ImportJob, Question
from quizforge.pipeline.contracts import ChunkResult


def latest_jobs(session: Session, document_ids: Iterable[int]) -> dict[int, ImportJobSummary]:
    jobs = session.scalars(select(ImportJob).where(ImportJob.document_id.in_(document_ids))
                           .order_by(ImportJob.created_at, ImportJob.job_id))
    return {job.document_id: ImportJobSummary.model_validate(job) for job in jobs}


def get_job(session: Session, *, job_id: str | None = None, document_id: int | None = None) -> ImportJobSummary:
    if document_id is None:
        job = session.get(ImportJob, job_id)
        if job:
            return ImportJobSummary.model_validate(job)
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
        with self.factory.begin() as session:
            job = self._locked(session)
            job.stage, job.status = stage, "running"
            if total_chunks is not None:
                job.total_chunks = total_chunks

    def commit_chunk(self, result: ChunkResult) -> None:
        with self.chunk_lock:
            if result.index in self.counts:
                return
            with self.factory.begin() as session:
                job = self._locked(session)
                created = self._store(session, job, result)
            self.counts[result.index] = created

    def _store(self, session: Session, job: ImportJob, result: ChunkResult) -> int:
        document = session.get_one(Document, job.document_id)
        existing = set(session.scalars(select(Question.content_hash).where(
            Question.document_id == document.id,
            Question.content_hash.in_([item.content_hash for item in result.questions]),
        )))
        unique = []
        for item in result.questions:
            if item.content_hash not in existing:
                existing.add(item.content_hash)
                unique.append(item)
        # A later chunk may already be visible. Insert in source order while
        # keeping primary keys (and their answer/issue references) stable.
        first = 1 + sum(n for i, n in self.counts.items() if i < result.index)
        if unique:
            suffix = update(Question).where(Question.document_id == document.id)
            session.execute(suffix.where(Question.order_index >= first)
                            .values(order_index=-Question.order_index, updated_at=Question.updated_at))
            session.execute(suffix.where(Question.order_index < 0)
                            .values(order_index=len(unique) - Question.order_index, updated_at=Question.updated_at))
        for position, item in enumerate(unique, first):
            q = item.candidate
            session.add(Question(
                document_id=document.id, import_job_id=job.job_id, order_index=position,
                question_no=q.question_no, type=q.type, stem=q.stem, answer=store_answer(q.answer),
                options=[opt.model_dump() for opt in q.options], analysis=q.analysis, key_points=q.key_points,
                review_status=resolve_review_status(q.answer, edited=False), source_excerpt=item.source_excerpt,
                extraction_source=item.extraction_source, content_hash=item.content_hash,
            ))
        report = list(document.extraction_report or [])
        for failure in result.failures:
            excerpt = failure.source_excerpt[:50]
            report.append({"reason": failure.reason, "excerpt": excerpt})
            session.add(ExtractionFailureRecord(
                document_id=document.id, reason=failure.reason, excerpt=excerpt,
                source_excerpt=failure.source_excerpt,
                recognized=failure.recognized.model_dump() if failure.recognized else None,
            ))
        document.extraction_report = report
        job.rule_extracted_count += sum(item.extraction_source == "rule" for item in unique)
        job.llm_extracted_count += sum(item.extraction_source == "llm" for item in unique)
        job.created_questions_count += len(unique)
        job.failed_items_count += len(result.failures)
        job.completed_chunks += 1
        job.stage = "validate" if job.completed_chunks == job.total_chunks else "extract"
        document.question_count, document.failed_count = job.created_questions_count, job.failed_items_count
        return len(unique)

    def finish(self, message: str | None = None) -> bool:
        with self.factory.begin() as session:
            job = self._locked(session)
            document = session.get_one(Document, job.document_id)
            if job.created_questions_count == 0:
                status = DocumentStatus.FAILED
                message = message or "未抽取到有效题目"
            elif message or job.failed_items_count:
                status = DocumentStatus.PARTIAL
            else:
                status = DocumentStatus.SUCCESS
            job.stage, job.status, job.error_message = "finished", status.value, message
            document.status, document.error_message = status, message
            return bool(job.created_questions_count)
