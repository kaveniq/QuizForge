from __future__ import annotations

import asyncio
import json
import logging
import re
from datetime import UTC
from hashlib import sha256
from math import isfinite
from ntpath import splitdrive
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from typing import NoReturn
from unicodedata import normalize
from uuid import uuid4

from pydantic import ValidationError
from sqlalchemy.orm import Session

from quizforge.config import Settings
from quizforge.domain.answer_format import read_answer, store_answer
from quizforge.domain.enums import DocumentStatus, ExtractionFailureStatus, QuestionType
from quizforge.domain.schemas import (
    CleaningSummary,
    DocumentCanonicalTextResponse,
    ImportAccepted, ImportJobSummary,
    DocumentDeleteResponse,
    DocumentImportResponse,
    DocumentRecoverySummary,
    DocumentResponse,
    ExtractionFailure,
    ExtractionFailureDetail,
    ExtractionFailurePage,
    ExtractionRetryItem,
    ExtractionRetryResponse,
    FailureDocumentSummary,
    Page,
    QuestionCandidate,
    QuestionPreview,
    QuestionRecoveryInput,
    QuestionRecoveryResponse,
    QuestionRecoverySubmission,
    RecognizedQuestion,
)
from quizforge.domain.validators import (
    resolve_review_status, validate_question, validate_question_or_raise,
)
from quizforge.errors import ErrorCode, QuizForgeError
from quizforge.ingestion.base_parser import ParserRegistry
from quizforge.ingestion.docx_parser import DocxParser
from quizforge.ingestion.llm_client import LLMClient, OpenAICompatibleClient
from quizforge.persistence.import_jobs import get_job, latest_jobs
from quizforge.persistence.models import Bank, Document, ExtractionFailureRecord, ImportJob, Question, utc_now
from quizforge.pipeline.contracts import NormalizeConfig
from quizforge.pipeline.text import Fragment, chunk as chunk_fragments, normalize_document
from quizforge.pipeline.validate import content_hash
from quizforge.services.import_manager import ImportManager
from quizforge.persistence.repositories import (
    BankRepository,
    DocumentRepository,
    ExtractionFailureRepository,
    QuestionRepository,
    backup_database,
)

logger = logging.getLogger(__name__)

DocumentListResponse = Page[DocumentRecoverySummary]

# These lengths come from the API and report contracts.
_PREVIEW_LIMIT = 10
_REPORT_EXCERPT_LENGTH = 50
_NO_VALID_QUESTIONS = "未抽取到有效题目"
_QUESTION_NUMBER = re.compile(
    r"^[^\S\n]*(?:第[^\S\n]*(\d+)[^\S\n]*题|[（(](\d+)[）)]|(\d+)[^\S\n]*[.．、）)])",
    re.MULTILINE,
)


def _sanitize_filename(filename: str) -> str:
    basename = splitdrive(filename.replace("\\", "/").rsplit("/", 1)[-1])[1]
    basename = re.sub(r'\.{2,}|[<>:"|?*\x00-\x1f]', "", basename).strip().rstrip(". ")
    return basename or "upload.docx"


def _reject_json_constant(value: str) -> NoReturn:
    raise ValueError(f"不是合法的 JSON 常量：{value}")


def _finite_json_number(value: str) -> float:
    number = float(value)
    if not isfinite(number):
        raise ValueError("抽取结果包含超出范围的数字")
    return number


def _stem_key(stem: str) -> str:
    return "".join(normalize("NFKC", stem).casefold().split())


def _source_excerpt(
    chunk: str, question_no: str, stem: str = "", *, allow_fallback: bool = True,
) -> str:
    numbered = list(_QUESTION_NUMBER.finditer(chunk))
    stem = stem.strip()
    position = chunk.find(stem) if stem else -1
    if position >= 0:
        start = chunk.rfind("\n", 0, position) + 1
        end = position + len(stem)
        if any(match.start() == start for match in numbered):
            boundary = next((match.start() for match in numbered if match.start() >= end), len(chunk))
        else:
            newline = chunk.find("\n", end)
            boundary = len(chunk) if newline == -1 else newline
        return chunk[start:boundary].strip()

    question_no = normalize("NFKC", question_no)
    for index, match in enumerate(numbered):
        number = next(number for number in match.groups() if number is not None)
        if normalize("NFKC", number) == question_no:
            boundary = numbered[index + 1].start() if index + 1 < len(numbered) else len(chunk)
            return chunk[match.start():boundary].strip()
    return chunk.lstrip().partition("\n")[0] if allow_fallback else ""


class _CapturedFailure(ExtractionFailure):
    source_excerpt: str | None = None
    recognized: RecognizedQuestion | None = None

    def to_record(self, document_id: int) -> ExtractionFailureRecord:
        return ExtractionFailureRecord(
            document_id=document_id,
            reason=self.reason,
            excerpt=self.excerpt,
            source_excerpt=self.source_excerpt,
            recognized=self.recognized.model_dump() if self.recognized is not None else None,
        )


def _capture_failure(
    chunk: str, raw: object, reason: str, excerpt: str,
) -> _CapturedFailure:
    recognized = RecognizedQuestion.model_validate(raw) if isinstance(raw, dict) else None
    question_no = recognized.question_no if recognized is not None else None
    stem = recognized.stem if recognized is not None else None
    source = _source_excerpt(
        chunk,
        question_no if isinstance(question_no, str) else "",
        stem if isinstance(stem, str) else "",
        allow_fallback=False,
    )
    return _CapturedFailure(
        reason=reason, excerpt=excerpt, source_excerpt=source or None, recognized=recognized,
    )


def _validate_candidate(
    index: int, raw: object, chunk: str,
) -> QuestionCandidate | _CapturedFailure:
    stem = raw.get("stem") if isinstance(raw, dict) else None
    excerpt = stem[:_REPORT_EXCERPT_LENGTH] if isinstance(stem, str) else ""
    violations = validate_question(raw) if isinstance(raw, dict) else []
    if violations:
        for violation in violations:
            logger.warning(
                "抽取题目校验失败",
                extra={"fields": {"index": index, "rule": violation.code}},
            )
        return _capture_failure(
            chunk, raw,
            reason="；".join(f"{violation.code}: {violation.message}" for violation in violations),
            excerpt=excerpt,
        )
    try:
        return QuestionCandidate.model_validate(raw)
    except ValidationError as error:
        logger.warning("抽取题目结构无效", extra={"fields": {"index": index, "rule": "schema"}})
        errors = error.errors(include_url=False, include_context=False, include_input=False)
        return _capture_failure(
            chunk, raw,
            reason="；".join(
                f"{'.'.join(map(str, item['loc'])) or 'question'}: {item['msg']}" for item in errors
            ),
            excerpt=excerpt,
        )


class ExtractionService:
    def __init__(
        self,
        session: Session,
        settings: Settings,
        parser_registry: ParserRegistry | None = None,
        llm_client: LLMClient | None = None,
    ) -> None:
        self._session = session
        self._settings = settings
        self._banks = BankRepository(session)
        self._documents = DocumentRepository(session)
        self._questions = QuestionRepository(session)
        self._failures = ExtractionFailureRepository(session)
        if parser_registry is None:
            parser_registry = ParserRegistry()
            parser_registry.register(DocxParser())
        self._parsers = parser_registry
        self._llm_client = OpenAICompatibleClient(settings) if llm_client is None else llm_client

    async def enqueue(self, manager: ImportManager, bank_id: int, filename: str, content: bytes) -> ImportAccepted:
        name = _sanitize_filename(filename)
        parser = self._parsers.resolve(name)
        if len(content) > self._settings.max_upload_mb * 1024 * 1024:
            raise QuizForgeError(ErrorCode.FILE_TOO_LARGE, "文件超过上传大小上限")
        accepted, path = await asyncio.to_thread(self._reserve, bank_id, name, content)
        manager.submit(accepted.job_id, path, parser, self._llm_client)
        return accepted

    def _reserve(self, bank_id: int, name: str, content: bytes) -> tuple[ImportAccepted, Path]:
        saved: Path | None = None
        try:
            digest = sha256(content).hexdigest()
            document = self._documents.create_for_import(bank_id, name, digest)
            if document is None:
                self._require_bank(bank_id)
                self._check_duplicate(digest)
                raise RuntimeError("无法创建文档")
            uploads = self._upload_directory()
            uploads.mkdir(parents=True, exist_ok=True)
            path = uploads / f"{document.id}_{name}"
            with path.open("xb") as upload:
                saved = path
                upload.write(content)
            document.file_path = path.relative_to(uploads.parent).as_posix()
            job = ImportJob(job_id=str(uuid4()), document_id=document.id, status="queued")
            self._session.add(job)
            response = ImportAccepted.model_validate(job)
            self._session.commit()
            logger.info("后台导入已受理", extra={"fields": {"job_id": response.job_id, "file_hash": digest}})
            return response, path
        except Exception:
            if saved is not None:
                self._unlink_upload(saved)
            self._session.rollback()
            raise

    def import_status(self, *, document_id: int | None = None, job_id: str | None = None) -> ImportJobSummary:
        return get_job(self._session, document_id=document_id, job_id=job_id)

    def get_canonical_text(
        self, document_id: int, *, require_available: bool = False,
    ) -> DocumentCanonicalTextResponse:
        try:
            document = self._documents.get(document_id)
            if document is None:
                raise self._document_not_found(document_id)
            has_text = document.has_canonical_text
            if require_available and not has_text:
                raise QuizForgeError(
                    ErrorCode.DOCUMENT_NOT_FOUND,
                    "该文档暂无可用的标准干净文本",
                    detail={"document_id": document_id},
                )
            summary = (
                CleaningSummary.model_validate(document.cleaning_summary)
                if document.cleaning_summary is not None
                else None
            )
            return DocumentCanonicalTextResponse(
                document_id=document.id,
                filename=document.filename,
                has_canonical_text=has_text,
                canonical_text=document.canonical_text if has_text else None,
                cleaned_at=document.cleaned_at,
                cleaning_summary=summary,
            )
        except Exception:
            self._session.rollback()
            raise

    def _normalize_config(self) -> NormalizeConfig:
        return NormalizeConfig(
            strip_headers_footers=self._settings.pipeline_strip_headers_footers,
            stitch_broken_lines=self._settings.pipeline_stitch_broken_lines,
            merge_detached_answers=self._settings.pipeline_merge_detached_answers,
            header_footer_min_repeat=self._settings.pipeline_header_footer_min_repeat,
        )

    def import_document(self, bank_id: int, filename: str, content: bytes) -> DocumentImportResponse:
        started_at = perf_counter()
        saved_path: Path | None = None
        log_fields: dict[str, object] | None = None
        committed: DocumentResponse | None = None
        try:
            try:
                self._require_bank(bank_id)
                filename = _sanitize_filename(filename)
                parser = self._parsers.resolve(filename)
                if len(content) > self._settings.max_upload_mb * 1024 * 1024:
                    raise QuizForgeError(ErrorCode.FILE_TOO_LARGE, "文件超过上传大小上限")

                file_hash = sha256(content).hexdigest()
                api_key = self._settings.llm_api_key.get_secret_value().strip()
                log_fields = {
                    "filename": filename.replace(api_key, "***") if api_key else filename,
                    "file_hash": file_hash,
                }
                logger.info("开始导入文档", extra={"fields": log_fields})
                self._check_duplicate(file_hash)
                # End the preliminary read before parsing or calling the model.
                self._session.rollback()

                uploads = self._upload_directory()
                uploads.mkdir(parents=True, exist_ok=True)
                with TemporaryDirectory(dir=uploads) as staging:
                    staged_path = Path(staging) / f"0_{filename}"
                    staged_path.write_bytes(content)
                    text = parser.parse(staged_path)
                normalized = normalize_document(text, self._normalize_config())
                cleaned_text = normalized.canonical_text if normalized.canonical_text.strip() else None
                questions, failures, skipped_duplicates = self._execute_extraction(
                    cleaned_text or text,
                    fragments=normalized.fragments,
                )

                document = self._documents.create_for_import(bank_id, filename, file_hash)
                if document is None:
                    self._require_bank(bank_id)
                    self._check_duplicate(file_hash)
                    raise RuntimeError("未能写入导入文档")

                path = uploads / f"{document.id}_{filename}"
                with path.open("xb") as upload:
                    saved_path = path
                    upload.write(content)
                document.file_path = path.relative_to(uploads.parent).as_posix()
                document.canonical_text = cleaned_text
                document.cleaned_at = utc_now()
                document.cleaning_summary = normalized.report.to_dict()
                document.duplicate_skipped_count = skipped_duplicates

                if not questions and not failures:
                    failures.append(_CapturedFailure(
                        reason=_NO_VALID_QUESTIONS,
                        excerpt="",
                        source_excerpt=text or None,
                    ))
                report = [
                    ExtractionFailure(reason=failure.reason, excerpt=failure.excerpt)
                    for failure in failures
                ]
                document.question_count = len(questions)
                document.failed_count = len(report)
                document.extraction_report = [failure.model_dump() for failure in report]
                if questions:
                    document.status = DocumentStatus.PARTIAL if report else DocumentStatus.SUCCESS
                    for question in questions:
                        question.document_id = document.id
                    self._questions.create_many(questions)
                else:
                    document.status = DocumentStatus.FAILED
                    document.error_message = _NO_VALID_QUESTIONS
                self._documents.update(document)
                self._failures.create_many(failure.to_record(document.id) for failure in failures)

                response = DocumentImportResponse(
                    document=DocumentResponse.model_validate(document),
                    preview=[
                        QuestionPreview.model_validate(item) for item in questions[:_PREVIEW_LIMIT]
                    ],
                    report=report,
                )
                self._session.commit()
                committed = response.document
            except Exception:
                try:
                    # Remove the file before rollback makes the ID available for reuse.
                    if saved_path is not None:
                        self._unlink_upload(saved_path)
                finally:
                    self._session.rollback()
                raise

            if committed.status == DocumentStatus.FAILED:
                raise QuizForgeError(
                    ErrorCode.EXTRACTION_FAILED,
                    _NO_VALID_QUESTIONS,
                    detail={
                        "document_id": committed.id,
                        "status": committed.status.value,
                        "report": [failure.model_dump() for failure in response.report],
                    },
                )
            self._backup_after_import()
            return response
        finally:
            if log_fields is not None:
                logger.info(
                    "结束导入文档",
                    extra={"fields": {
                        **log_fields,
                        "status": committed.status.value if committed is not None else "aborted",
                        "question_count": committed.question_count if committed is not None else 0,
                        "failed_count": committed.failed_count if committed is not None else 0,
                        "duration_ms": round((perf_counter() - started_at) * 1000, 2),
                    }},
                )

    def list_documents(self, bank_id: int, skip: int = 0, limit: int = 20) -> DocumentListResponse:
        try:
            self._require_bank(bank_id)
            items, total = self._documents.list_summaries(bank_id, skip=skip, limit=limit)
            counts = self._failures.counts(item.id for item in items)
            jobs = latest_jobs(self._session, (item.id for item in items))
            return DocumentListResponse(
                items=[self._document_summary(item, counts.get(item.id, (0, 0)), jobs.get(item.id)) for item in items],
                total=total,
                skip=skip,
                limit=limit,
            )
        except Exception:
            self._session.rollback()
            raise

    def list_extraction_failures(
        self,
        document_id: int,
        skip: int = 0,
        limit: int = 20,
        status: ExtractionFailureStatus | None = None,
    ) -> ExtractionFailurePage:
        try:
            document = self._documents.get_summary(document_id)
            if document is None:
                raise self._document_not_found(document_id)
            counts = self._failures.counts([document_id]).get(document_id, (0, 0))
            total_count, recovered_count = counts
            if status is ExtractionFailureStatus.PENDING:
                filtered_total = total_count - recovered_count
            elif status is ExtractionFailureStatus.RECOVERED:
                filtered_total = recovered_count
            else:
                filtered_total = total_count
            return ExtractionFailurePage(
                document=FailureDocumentSummary(
                    **self._document_summary(document, counts, latest_jobs(self._session, [document_id]).get(document_id)).model_dump(),
                    retryable_count=self._failures.count_retryable(document_id),
                ),
                items=[
                    self._failure_detail(item)
                    for item in self._failures.list(document_id, skip, limit, status=status)
                ],
                total=filtered_total,
                skip=skip,
                limit=limit,
            )
        except Exception:
            self._session.rollback()
            raise

    def recover_failure(
        self, document_id: int, failure_id: int, payload: QuestionRecoverySubmission | None,
    ) -> QuestionRecoveryResponse:
        try:
            failure = self._failures.lock_for_recovery(document_id, failure_id)
            if failure is None:
                raise self._document_not_found(document_id, failure_id)
            question_id = failure.recovered_question_id
            if question_id is None:
                question_id = self._append_corrected_question(failure, payload)
            question = self._questions.get_detail(question_id)
            if question is None:
                raise RuntimeError("失败明细关联的题目不存在")
            response = QuestionRecoveryResponse(failure=self._failure_detail(failure), question=question)
            self._session.commit()
            return response
        except Exception:
            self._session.rollback()
            raise

    def _append_corrected_question(
        self, failure: ExtractionFailureRecord, payload: QuestionRecoverySubmission | None,
    ) -> int:
        try:
            candidate = QuestionRecoveryInput.model_validate(payload.root if payload is not None else None)
        except ValidationError as error:
            details = [
                {"loc": ["body", *entry["loc"]], "type": entry["type"]}
                for entry in error.errors()
            ]
            raise QuizForgeError(ErrorCode.INVALID_INPUT, "请求参数无效", detail=details) from error
        fields = candidate.model_dump()
        validate_question_or_raise(fields)
        question_no = (failure.recognized or {}).get("question_no")
        digest = content_hash(QuestionType(candidate.type), candidate.stem, candidate.answer)
        existing = self._questions.get_by_hash(failure.document_id, digest)
        if existing is not None:
            raise QuizForgeError(ErrorCode.QUESTION_VALIDATION_FAILED, "文档中已存在相同题目")
        question = self._questions.create(Question(
            extraction_source="manual", content_hash=digest,
            document_id=failure.document_id,
            order_index=self._questions.next_order_index(failure.document_id),
            question_no=question_no if isinstance(question_no, str) else "",
            type=QuestionType(candidate.type),
            stem=candidate.stem,
            options=fields["options"],
            answer=store_answer(candidate.answer),
            analysis=candidate.analysis,
            key_points=candidate.key_points,
            review_status=resolve_review_status(candidate.answer, edited=True),
            source_excerpt=failure.source_excerpt or "",
        ))
        failure.recovered_question_id = question.id
        self._failures.update(failure)
        return question.id

    def retry_failures(
        self, document_id: int, failure_id: int | None = None,
    ) -> ExtractionRetryResponse:
        try:
            if self._documents.get(document_id) is None:
                raise self._document_not_found(document_id, failure_id)
            failure_ids = self._failures.list_ids(document_id) if failure_id is None else [failure_id]
            self._session.rollback()
            items = [
                self._retry_failure(document_id, item_id, required=failure_id is not None)
                for item_id in failure_ids
            ]
        except Exception:
            self._session.rollback()
            raise
        succeeded = [item for item in items if item.status == "succeeded"]
        failed = sum(item.status == "failed" for item in items)
        if succeeded:
            self._backup_after_import()
        return ExtractionRetryResponse(
            items=items, total=len(items), processed=len(succeeded) + failed,
            succeeded=len(succeeded), created_questions=sum(len(item.question_ids) for item in succeeded),
            failed=failed, skipped_no_excerpt=sum(item.status == "skipped_no_excerpt" for item in items),
            skipped_resolved=sum(item.status == "skipped_resolved" for item in items),
        )

    def _retry_failure(self, document_id: int, failure_id: int, *, required: bool) -> ExtractionRetryItem:
        failure = self._failures.get(failure_id)
        if failure is None or failure.document_id != document_id:
            self._session.rollback()
            if required:
                raise self._document_not_found(document_id, failure_id)
            return ExtractionRetryItem(failure_id=failure_id, status="failed", reason="失败明细已删除")
        skipped = self._retry_skip(failure)
        source = failure.source_excerpt or ""
        self._session.rollback()
        if skipped is not None:
            return skipped

        try:
            questions, errors, _ = self._execute_extraction(source, distinguish_types=True)
            reason = "；".join(dict.fromkeys(item.reason for item in errors)) or _NO_VALID_QUESTIONS
        except QuizForgeError as error:
            if error.code not in (ErrorCode.LLM_UPSTREAM_ERROR, ErrorCode.LLM_TIMEOUT):
                raise
            questions, reason = [], error.message

        failure = self._failures.lock_for_recovery(document_id, failure_id)
        if failure is None:
            self._session.rollback()
            if required:
                raise self._document_not_found(document_id, failure_id)
            return ExtractionRetryItem(failure_id=failure_id, status="failed", reason="失败明细已删除")
        skipped = self._retry_skip(failure)
        if skipped is not None:
            self._session.rollback()
            return skipped

        seen = {(kind, _stem_key(stem)) for kind, stem in self._questions.list_stems(document_id)}
        candidates: list[Question] = []
        seen_hashes: set[str] = set()
        for question in questions:
            if (question.type, _stem_key(question.stem)) in seen:
                continue
            digest = content_hash(question.type, question.stem, read_answer(question.type, question.answer))
            if digest in seen_hashes or self._questions.get_by_hash(document_id, digest) is not None:
                continue
            seen_hashes.add(digest)
            question.content_hash = digest
            candidates.append(question)
        if not candidates:
            failure.reason = "识别出的题目已存在" if questions else reason
            result = ExtractionRetryItem(failure_id=failure_id, status="failed", reason=failure.reason)
        else:
            first_index = self._questions.next_order_index(document_id)
            for order_index, question in enumerate(candidates, first_index):
                question.extraction_source = "llm"
                question.document_id = document_id
                question.order_index = order_index
            self._questions.create_many(candidates)
            question_ids = [question.id for question in candidates]
            failure.recovered_question_id = question_ids[0]
            failure.retry_question_ids = question_ids
            result = ExtractionRetryItem(failure_id=failure_id, status="succeeded", question_ids=question_ids)

        self._session.commit()
        return result

    @staticmethod
    def _retry_skip(failure: ExtractionFailureRecord) -> ExtractionRetryItem | None:
        if failure.recovered_question_id is not None:
            return ExtractionRetryItem(
                failure_id=failure.id, status="skipped_resolved",
                question_ids=failure.retry_question_ids or [failure.recovered_question_id],
            )
        if not (failure.source_excerpt or "").strip():
            return ExtractionRetryItem(failure_id=failure.id, status="skipped_no_excerpt")
        return None

    @staticmethod
    def _document_summary(
        document: Document | DocumentResponse, counts: tuple[int, int], job: ImportJobSummary | None = None,
    ) -> DocumentRecoverySummary:
        total, recovered = counts
        base = (
            document
            if isinstance(document, DocumentResponse)
            else DocumentResponse.model_validate(document)
        )
        return DocumentRecoverySummary(
            **base.model_dump(),
            latest_import_job=job,
            pending_count=total - recovered,
            recovered_count=recovered,
            unavailable_count=max(base.failed_count - total, 0),
        )

    @staticmethod
    def _failure_detail(failure: ExtractionFailureRecord) -> ExtractionFailureDetail:
        question_id = failure.recovered_question_id
        return ExtractionFailureDetail(
            id=failure.id,
            reason=failure.reason,
            excerpt=failure.excerpt,
            source_excerpt=failure.source_excerpt,
            recognized=RecognizedQuestion.model_validate(failure.recognized or {}),
            status=(
                ExtractionFailureStatus.PENDING if question_id is None
                else ExtractionFailureStatus.RECOVERED
            ),
            recovered_question_id=question_id,
        )

    @staticmethod
    def _document_not_found(document_id: int, failure_id: int | None = None) -> QuizForgeError:
        if failure_id is None:
            return QuizForgeError(
                ErrorCode.DOCUMENT_NOT_FOUND, "文档不存在", detail={"document_id": document_id},
            )
        return QuizForgeError(
            ErrorCode.DOCUMENT_NOT_FOUND,
            "文档或失败明细不存在",
            detail={"document_id": document_id, "failure_id": failure_id},
        )

    def delete_document(self, document_id: int) -> DocumentDeleteResponse:
        try:
            document = self._documents.get(document_id)
            if document is None:
                raise self._document_not_found(document_id)
            file_path = document.file_path
            cascade = self._documents.delete(document)
            self._session.commit()
        except Exception:
            self._session.rollback()
            raise

        try:
            relative_path = Path(file_path)
            uploads = self._upload_directory()
            if relative_path.parent != Path(uploads.name) or relative_path.name == "..":
                logger.warning(
                    "跳过文档删除后的非法上传路径", extra={"fields": {"document_id": document_id}}
                )
            else:
                self._unlink_upload(uploads / relative_path.name)
        except (OSError, RuntimeError) as error:
            logger.warning("无法访问上传目录", extra={"fields": {"exception": type(error).__name__}})
        return DocumentDeleteResponse(deleted=True, deleted_questions=cascade.deleted_questions)

    def _execute_extraction(
        self,
        text: str,
        *,
        distinguish_types: bool = False,
        fragments: list[Fragment] | None = None,
    ) -> tuple[list[Question], list[_CapturedFailure], int]:
        questions: list[Question] = []
        report: list[_CapturedFailure] = []
        seen_hashes: set[str] = set()
        skipped_duplicates = 0
        items = (
            fragments
            if fragments is not None
            else normalize_document(text, self._normalize_config()).fragments
        )
        if not items and text.strip():
            items = [Fragment(text.strip(), text)]
        batches = chunk_fragments(items, self._settings.extract_chunk_chars, 0)
        chunks = ["\n\n".join(fragment.text for fragment in batch) for batch in batches]
        for chunk in chunks:
            candidates, failures = self._extract_chunk(chunk)
            report.extend(failures)
            for candidate in candidates:
                digest = content_hash(candidate.type, candidate.stem, candidate.answer)
                if digest in seen_hashes:
                    skipped_duplicates += 1
                    continue
                seen_hashes.add(digest)
                questions.append(Question(
                    order_index=len(questions) + 1,
                    question_no=candidate.question_no,
                    type=candidate.type,
                    stem=candidate.stem,
                    options=[option.model_dump() for option in candidate.options],
                    answer=store_answer(candidate.answer),
                    analysis=candidate.analysis,
                    key_points=candidate.key_points,
                    review_status=resolve_review_status(candidate.answer, edited=False),
                    source_excerpt=_source_excerpt(chunk, candidate.question_no, candidate.stem),
                    content_hash=digest,
                ))
        return questions, report, skipped_duplicates

    def _extract_chunk(self, chunk: str) -> tuple[list[QuestionCandidate], list[_CapturedFailure]]:
        validation_error: str | None = None
        report: list[_CapturedFailure] = []
        for _ in range(self._settings.llm_max_retries + 1):
            if validation_error is None:
                raw = self._llm_client.extract(chunk)
            else:
                raw = self._llm_client.extract(chunk, validation_error=validation_error)
            try:
                payload = json.loads(
                    raw, parse_constant=_reject_json_constant, parse_float=_finite_json_number,
                )
                if not isinstance(payload, dict):
                    raise ValueError("抽取结果必须是 JSON 对象")
                candidates, skipped = payload.get("questions"), payload.get("skipped")
                if not isinstance(candidates, list) or not isinstance(skipped, list):
                    raise ValueError("questions 和 skipped 必须是数组")
            except ValueError as error:
                validation_error = str(error)
                report = [
                    _CapturedFailure(
                        reason=validation_error,
                        excerpt=chunk[:_REPORT_EXCERPT_LENGTH],
                        source_excerpt=chunk,
                    )
                ]
                continue

            valid: list[QuestionCandidate] = []
            failures: list[_CapturedFailure] = []
            for index, candidate in enumerate(candidates, start=1):
                result = _validate_candidate(index, candidate, chunk)
                if isinstance(result, _CapturedFailure):
                    failures.append(result)
                else:
                    valid.append(result)
            validation_error = "\n".join(failure.reason for failure in failures)
            for item in skipped:
                reason = item.get("reason") if isinstance(item, dict) else None
                question_no = item.get("question_no") if isinstance(item, dict) else None
                if isinstance(reason, str) and reason.strip():
                    excerpt = _source_excerpt(chunk, question_no) if isinstance(question_no, str) else ""
                    failures.append(_capture_failure(
                        chunk, item, reason, excerpt[:_REPORT_EXCERPT_LENGTH],
                    ))
                else:
                    failures.append(_capture_failure(chunk, item, "skipped 条目缺少有效原因", ""))
            if valid or not candidates:
                return valid, failures or report
            report = failures
        return [], report

    def _require_bank(self, bank_id: int) -> Bank:
        bank = self._banks.get(bank_id)
        if bank is None:
            raise QuizForgeError(ErrorCode.BANK_NOT_FOUND, "题库不存在", detail={"bank_id": bank_id})
        return bank

    def _check_duplicate(self, file_hash: str) -> None:
        existing = self._documents.get_by_hash(file_hash)
        if existing is None:
            return
        bank = self._require_bank(existing.bank_id)
        created_at = existing.created_at
        if created_at.tzinfo is None:
            created_at = created_at.replace(tzinfo=UTC)
        raise QuizForgeError(
            ErrorCode.DUPLICATE_DOCUMENT,
            "该文件已导入过",
            detail={
                "bank_name": bank.name,
                "filename": existing.filename,
                "imported_at": created_at.astimezone(UTC).isoformat().replace("+00:00", "Z"),
            },
        )

    def _upload_directory(self) -> Path:
        relative = self._settings.uploads_dir.relative_to(self._settings.data_dir)
        uploads = self._settings.data_dir.resolve() / relative
        if uploads.resolve() != uploads:
            raise OSError("上传目录指向其他路径")
        return uploads

    @staticmethod
    def _unlink_upload(path: Path) -> None:
        try:
            path.unlink(missing_ok=True)
        except (OSError, ValueError) as error:
            logger.warning("清理上传文件失败", extra={"fields": {"exception": type(error).__name__}})

    def _backup_after_import(self) -> None:
        try:
            engine = self._session.get_bind().engine
            if engine.url.database in (None, "", ":memory:") or engine.url.query.get("mode") == "memory":
                logger.warning("内存数据库跳过导入备份")
                return
            backup_database(engine, self._settings)
        except Exception as error:
            logger.warning("导入后备份失败", extra={"fields": {"exception": type(error).__name__}})
