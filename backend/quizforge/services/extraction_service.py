from __future__ import annotations

import json
import logging
import re
from datetime import UTC
from hashlib import sha256
from ntpath import splitdrive
from pathlib import Path
from time import perf_counter
from typing import NoReturn
from unicodedata import normalize

from pydantic import ValidationError
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from quizforge.config import Settings
from quizforge.domain.enums import DocumentStatus
from quizforge.domain.schemas import (
    DocumentDeleteResponse,
    DocumentImportResponse,
    DocumentResponse,
    DocumentSummary,
    ExtractionFailure,
    Page,
    QuestionCandidate,
    QuestionPreview,
)
from quizforge.domain.validators import resolve_review_status, validate_question
from quizforge.errors import ErrorCode, QuizForgeError
from quizforge.ingestion.base_parser import ParserRegistry
from quizforge.ingestion.chunker import chunk_text
from quizforge.ingestion.docx_parser import DocxParser
from quizforge.ingestion.llm_client import LLMClient, OpenAICompatibleClient
from quizforge.persistence.models import Bank, Document, Question
from quizforge.persistence.repositories import (
    BankRepository,
    DocumentRepository,
    QuestionRepository,
    backup_database,
)

logger = logging.getLogger(__name__)

DocumentListResponse = Page[DocumentSummary]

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


def _source_excerpt(chunk: str, question_no: str, stem: str = "") -> str:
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
    return chunk.lstrip().partition("\n")[0]


def _validate_candidate(index: int, raw: object) -> QuestionCandidate | ExtractionFailure:
    stem = raw.get("stem") if isinstance(raw, dict) else None
    excerpt = stem[:_REPORT_EXCERPT_LENGTH] if isinstance(stem, str) else ""
    violations = validate_question(raw) if isinstance(raw, dict) else []
    if violations:
        for violation in violations:
            logger.warning(
                "抽取题目校验失败",
                extra={"fields": {"index": index, "rule": violation.code}},
            )
        return ExtractionFailure(
            reason="；".join(f"{violation.code}: {violation.message}" for violation in violations),
            excerpt=excerpt,
        )
    try:
        return QuestionCandidate.model_validate(raw)
    except ValidationError as error:
        logger.warning("抽取题目结构无效", extra={"fields": {"index": index, "rule": "schema"}})
        errors = error.errors(include_url=False, include_context=False, include_input=False)
        return ExtractionFailure(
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
        if parser_registry is None:
            parser_registry = ParserRegistry()
            parser_registry.register(DocxParser())
        self._parsers = parser_registry
        self._llm_client = OpenAICompatibleClient(settings) if llm_client is None else llm_client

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

                document = Document(
                    bank_id=bank_id,
                    filename=filename,
                    file_hash=file_hash,
                    file_path="",
                    status=DocumentStatus.PENDING,
                )
                try:
                    self._documents.create(document)
                except IntegrityError:
                    # A competing import may win between the lookup and the insert.
                    self._session.rollback()
                    self._check_duplicate(file_hash)
                    raise

                uploads = self._upload_directory()
                uploads.mkdir(parents=True, exist_ok=True)
                path = uploads / f"{document.id}_{filename}"
                with path.open("xb") as upload:
                    saved_path = path
                    upload.write(content)
                document.file_path = path.relative_to(uploads.parent).as_posix()

                text = parser.parse(path)
                questions, report = self._execute_extraction(document.id, text)
                if not questions and not report:
                    report.append(ExtractionFailure(reason=_NO_VALID_QUESTIONS, excerpt=""))
                document.question_count = len(questions)
                document.failed_count = len(report)
                document.extraction_report = [failure.model_dump() for failure in report]
                if questions:
                    document.status = DocumentStatus.PARTIAL if report else DocumentStatus.SUCCESS
                    self._questions.create_many(questions)
                else:
                    document.status = DocumentStatus.FAILED
                    document.error_message = _NO_VALID_QUESTIONS
                self._documents.update(document)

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
            items, total = self._documents.list(bank_id, skip=skip, limit=limit)
            return DocumentListResponse(
                items=[DocumentSummary.model_validate(item) for item in items],
                total=total,
                skip=skip,
                limit=limit,
            )
        except Exception:
            self._session.rollback()
            raise

    def delete_document(self, document_id: int) -> DocumentDeleteResponse:
        try:
            document = self._documents.get(document_id)
            if document is None:
                raise QuizForgeError(
                    ErrorCode.DOCUMENT_NOT_FOUND, "文档不存在", detail={"document_id": document_id}
                )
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
        self, document_id: int, text: str
    ) -> tuple[list[Question], list[ExtractionFailure]]:
        questions: list[Question] = []
        report: list[ExtractionFailure] = []
        seen: set[str] = set()
        chunks = chunk_text(text, self._settings.extract_chunk_chars, self._settings.extract_chunk_overlap)
        for chunk in chunks:
            candidates, failures = self._extract_chunk(chunk)
            report.extend(failures)
            for candidate in candidates:
                stem_key = "".join(normalize("NFKC", candidate.stem).casefold().split())
                if stem_key in seen:
                    report.append(ExtractionFailure(
                        reason="duplicate", excerpt=candidate.stem[:_REPORT_EXCERPT_LENGTH]
                    ))
                    continue
                seen.add(stem_key)
                questions.append(Question(
                    document_id=document_id,
                    order_index=len(questions) + 1,
                    question_no=candidate.question_no,
                    type=candidate.type,
                    stem=candidate.stem,
                    options=[option.model_dump() for option in candidate.options],
                    answer=candidate.answer,
                    analysis=candidate.analysis,
                    review_status=resolve_review_status(candidate.answer, edited=False),
                    source_excerpt=_source_excerpt(chunk, candidate.question_no, candidate.stem),
                ))
        return questions, report

    def _extract_chunk(self, chunk: str) -> tuple[list[QuestionCandidate], list[ExtractionFailure]]:
        validation_error: str | None = None
        report: list[ExtractionFailure] = []
        for _ in range(self._settings.llm_max_retries + 1):
            if validation_error is None:
                raw = self._llm_client.extract(chunk)
            else:
                raw = self._llm_client.extract(chunk, validation_error=validation_error)
            try:
                payload = json.loads(raw, parse_constant=_reject_json_constant)
                if not isinstance(payload, dict):
                    raise ValueError("抽取结果必须是 JSON 对象")
                candidates, skipped = payload.get("questions"), payload.get("skipped")
                if not isinstance(candidates, list) or not isinstance(skipped, list):
                    raise ValueError("questions 和 skipped 必须是数组")
            except ValueError as error:
                validation_error = str(error)
                report = [
                    ExtractionFailure(reason=validation_error, excerpt=chunk[:_REPORT_EXCERPT_LENGTH])
                ]
                continue

            valid: list[QuestionCandidate] = []
            failures: list[ExtractionFailure] = []
            for index, candidate in enumerate(candidates, start=1):
                result = _validate_candidate(index, candidate)
                if isinstance(result, ExtractionFailure):
                    failures.append(result)
                else:
                    valid.append(result)
            validation_error = "\n".join(failure.reason for failure in failures)
            for item in skipped:
                reason = item.get("reason") if isinstance(item, dict) else None
                question_no = item.get("question_no") if isinstance(item, dict) else None
                if isinstance(reason, str) and reason.strip():
                    excerpt = _source_excerpt(chunk, question_no) if isinstance(question_no, str) else ""
                    failures.append(ExtractionFailure(
                        reason=reason,
                        excerpt=excerpt[:_REPORT_EXCERPT_LENGTH],
                    ))
                else:
                    failures.append(ExtractionFailure(reason="skipped 条目缺少有效原因", excerpt=""))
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
