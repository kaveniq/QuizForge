"""QuizForge dual-mode adapter (offline + isolated e2e) for the generic Eval Harness."""

from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from eval_harness.schema import EvalCase, TargetResult
from eval_harness.target import BaseEvalTarget, TargetRegistry
from quizforge import __version__
from quizforge.config import Settings, load_settings
from quizforge.domain.answer_format import read_answer
from quizforge.ingestion.base_parser import BaseParser, ParserRegistry
from quizforge.ingestion.docx_parser import DocxParser
from quizforge.ingestion.llm_client import LLMClient
from quizforge.init_db import create_data_directories, upgrade_database
from quizforge.persistence.database import create_database_engine, create_session_factory
from quizforge.persistence.models import Document, ExtractionFailureRecord, ImportJob, Question
from quizforge.pipeline.contracts import CleanedQuestion, NormalizeConfig
from quizforge.pipeline.rules import parse_rule
from quizforge.pipeline.text import chunk as chunk_fragments
from quizforge.pipeline.text import normalize_document
from quizforge.pipeline.validate import validate as validate_item
from quizforge.services.bank_service import BankService
from quizforge.services.extraction_service import ExtractionService
from quizforge.services.import_manager import ImportManager


class _PlainTextParser(BaseParser):
    """Lightweight parser enabling .txt and .md evaluation fixtures."""

    @property
    def supported_extensions(self) -> tuple[str, ...]:
        return (".txt", ".md")

    def parse(self, file_path: Path) -> str:
        raw = file_path.read_bytes()
        for encoding in ("utf-8-sig", "utf-8", "gb18030"):
            try:
                return raw.decode(encoding)
            except UnicodeDecodeError:
                continue
        return raw.decode("utf-8", errors="replace")


def _default_parser_registry() -> ParserRegistry:
    registry = ParserRegistry()
    registry.register(DocxParser())
    registry.register(_PlainTextParser())
    return registry


def _serialize_cleaned_question(item: CleanedQuestion) -> dict[str, Any]:
    cand = item.candidate
    return {
        "question_no": cand.question_no,
        "type": cand.type.value,
        "stem": cand.stem,
        "options": [opt.model_dump() for opt in cand.options],
        "answer": cand.answer,
        "analysis": cand.analysis,
        "key_points": cand.key_points,
        "extraction_source": item.extraction_source,
        "content_hash": item.content_hash,
    }


async def _execute_async_import(
    temp_settings: Settings,
    session_factory: sessionmaker[Session],
    bank_id: int,
    filename: str,
    content: bytes,
    parser_registry: ParserRegistry,
    llm_client: LLMClient | None,
) -> tuple[int, str]:
    manager = ImportManager(temp_settings, session_factory)
    with session_factory() as session:
        service = ExtractionService(
            session,
            temp_settings,
            parser_registry=parser_registry,
            llm_client=llm_client,
        )
        accepted = await service.enqueue(manager, bank_id, filename, content)
    await manager.close()
    return accepted.document_id, accepted.job_id


def _run_coroutine(coro: Any) -> Any:
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)
    with ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(asyncio.run, coro).result()


class QuizForgePipelineTarget(BaseEvalTarget):
    """Dual-mode evaluation target for QuizForge's cleaning and extraction pipeline."""

    name = "quizforge-pipeline"

    def __init__(
        self,
        *,
        mode: str | None = None,
        settings: Settings | None = None,
        parser_registry: ParserRegistry | None = None,
        llm_client: LLMClient | None = None,
    ) -> None:
        self._settings = settings if settings is not None else load_settings()
        resolved_mode = (mode if mode is not None else self._settings.eval_default_mode).strip()
        if resolved_mode not in ("offline", "e2e"):
            raise ValueError(f"不支持的 QuizForge 测评模式 '{resolved_mode}'，仅支持 offline 或 e2e")
        self.mode = resolved_mode
        self._parsers = parser_registry if parser_registry is not None else _default_parser_registry()
        self._llm_client = llm_client

    def get_config_snapshot(self) -> dict[str, Any]:
        return {
            "target_name": self.name,
            "mode": self.mode,
            "app_version": __version__,
            "extract_chunk_chars": self._settings.extract_chunk_chars,
            "extraction_rule_first": self._settings.extraction_rule_first,
            "extraction_max_concurrency": self._settings.extraction_max_concurrency,
            "pipeline_strip_headers_footers": self._settings.pipeline_strip_headers_footers,
            "pipeline_stitch_broken_lines": self._settings.pipeline_stitch_broken_lines,
            "pipeline_merge_detached_answers": self._settings.pipeline_merge_detached_answers,
            "pipeline_header_footer_min_repeat": self._settings.pipeline_header_footer_min_repeat,
            "llm_model": self._settings.extraction_model.strip() or self._settings.llm_model,
        }

    def run(self, case: EvalCase) -> TargetResult:
        if self.mode == "offline":
            return self._run_offline(case)
        return self._run_e2e(case)

    def _normalize_config(self) -> NormalizeConfig:
        return NormalizeConfig(
            strip_headers_footers=self._settings.pipeline_strip_headers_footers,
            stitch_broken_lines=self._settings.pipeline_stitch_broken_lines,
            merge_detached_answers=self._settings.pipeline_merge_detached_answers,
            header_footer_min_repeat=self._settings.pipeline_header_footer_min_repeat,
        )

    def _read_case_text(self, case: EvalCase) -> str:
        if case.input_path:
            file_path = Path(case.input_path)
            if not file_path.is_file():
                raise FileNotFoundError(f"测评样本文件不存在: {file_path}")
            parser = self._parsers.resolve(file_path)
            return parser.parse(file_path)
        if case.input_data is not None:
            return str(case.input_data)
        raise ValueError(f"样本 '{case.id}' 缺少 input_path 或 input_data")

    def _run_offline(self, case: EvalCase) -> TargetResult:
        started_at = perf_counter()
        raw_text = self._read_case_text(case)
        normalized = normalize_document(raw_text, self._normalize_config())
        chunks = chunk_fragments(normalized.fragments, self._settings.extract_chunk_chars, 0)

        questions: list[dict[str, Any]] = []
        failures: list[dict[str, Any]] = []
        seen_hashes: set[str] = set()
        duplicate_skipped = 0

        if not chunks:
            failures.append({"reason": "文档没有可抽取文本", "source_excerpt": ""})
        else:
            for batch in chunks:
                for part in batch:
                    if not part.text.strip():
                        failures.append(
                            {"reason": "文档没有可抽取文本", "source_excerpt": part.original[:200]}
                        )
                        continue
                    candidate = parse_rule(part.text)
                    if candidate is None:
                        failures.append(
                            {
                                "reason": "规则预解析未命中（offline 模式未调用 LLM）",
                                "source_excerpt": part.original[:200],
                            }
                        )
                        continue
                    validated = validate_item(candidate, "rule", part.original)
                    if isinstance(validated, CleanedQuestion):
                        if validated.content_hash in seen_hashes:
                            duplicate_skipped += 1
                            continue
                        seen_hashes.add(validated.content_hash)
                        questions.append(_serialize_cleaned_question(validated))
                    else:
                        failures.append(
                            {
                                "reason": validated.reason,
                                "source_excerpt": validated.source_excerpt[:200],
                            }
                        )

        duration_ms = round((perf_counter() - started_at) * 1000, 2)
        cleaning_summary = normalized.report.to_dict()
        return TargetResult(
            case_id=case.id,
            status="ok",
            output={
                "questions": questions,
                "canonical_text": normalized.canonical_text,
                "cleaning_summary": cleaning_summary,
                "chunk_count": len(chunks),
                "failures": failures,
            },
            metrics={
                "duration_ms": duration_ms,
                "question_count": len(questions),
                "rule_count": len(questions),
                "llm_count": 0,
                "failure_count": len(failures),
                "duplicate_skipped_count": duplicate_skipped,
                "chunk_count": len(chunks),
                "token_usage": None,
            },
        )

    def _run_e2e(self, case: EvalCase) -> TargetResult:
        started_at = perf_counter()
        if case.input_path:
            file_path = Path(case.input_path)
            if not file_path.is_file():
                raise FileNotFoundError(f"测评样本文件不存在: {file_path}")
            filename = file_path.name
            raw_bytes = file_path.read_bytes()
        elif case.input_data is not None:
            filename = f"{case.id.replace('/', '_')}.txt"
            raw_bytes = str(case.input_data).encode("utf-8")
        else:
            raise ValueError(f"样本 '{case.id}' 缺少 input_path 或 input_data")

        with TemporaryDirectory(prefix="quizforge-eval-") as tmp_dir:
            tmp_root = Path(tmp_dir)
            temp_data_dir = tmp_root / "data"
            temp_db_path = temp_data_dir / "eval_temp.db"
            temp_db_url = f"sqlite:///{temp_db_path.as_posix()}"

            temp_settings = self._settings.model_copy(
                update={
                    "data_dir": temp_data_dir,
                    "database_url": temp_db_url,
                }
            )
            create_data_directories(temp_settings)

            temp_engine = create_database_engine(
                temp_db_url, busy_timeout_ms=temp_settings.db_busy_timeout_ms
            )
            try:
                upgrade_database(temp_engine)
                session_factory = create_session_factory(temp_engine)

                with session_factory() as session:
                    bank = BankService(session, temp_settings).create_bank("eval-temp-bank")

                document_id, job_id = _run_coroutine(
                    _execute_async_import(
                        temp_settings,
                        session_factory,
                        bank.id,
                        filename,
                        raw_bytes,
                        self._parsers,
                        self._llm_client,
                    )
                )

                with session_factory() as session:
                    document = session.get_one(Document, document_id)
                    job = session.get_one(ImportJob, job_id)
                    db_questions = list(
                        session.scalars(
                            select(Question)
                            .where(Question.document_id == document_id)
                            .order_by(Question.order_index)
                        )
                    )
                    db_failures = list(
                        session.scalars(
                            select(ExtractionFailureRecord)
                            .where(ExtractionFailureRecord.document_id == document_id)
                            .order_by(ExtractionFailureRecord.id)
                        )
                    )

                    questions = [
                        {
                            "question_no": q.question_no,
                            "type": q.type.value,
                            "stem": q.stem,
                            "options": list(q.options or []),
                            "answer": read_answer(q.type, q.answer),
                            "analysis": q.analysis,
                            "key_points": q.key_points,
                            "extraction_source": q.extraction_source,
                            "content_hash": q.content_hash,
                        }
                        for q in db_questions
                    ]
                    failures = [
                        {
                            "reason": f.reason,
                            "excerpt": f.excerpt,
                            "source_excerpt": (f.source_excerpt or "")[:200],
                        }
                        for f in db_failures
                    ]
                    canonical_text = document.canonical_text or ""
                    cleaning_summary = dict(document.cleaning_summary or {})
                    rule_count = int(job.rule_extracted_count)
                    llm_count = int(job.llm_extracted_count)
                    duplicate_skipped = int(job.skipped_duplicate_count)
                    chunk_count = int(job.total_chunks)
                    doc_status = document.status.value
            finally:
                # Release SQLite WAL/SHM file handles before TemporaryDirectory cleanup on Windows.
                temp_engine.dispose()

        duration_ms = round((perf_counter() - started_at) * 1000, 2)
        return TargetResult(
            case_id=case.id,
            status="ok",
            output={
                "questions": questions,
                "canonical_text": canonical_text,
                "cleaning_summary": cleaning_summary,
                "chunk_count": chunk_count,
                "failures": failures,
                "document_status": doc_status,
            },
            metrics={
                "duration_ms": duration_ms,
                "question_count": len(questions),
                "rule_count": rule_count,
                "llm_count": llm_count,
                "failure_count": len(failures),
                "duplicate_skipped_count": duplicate_skipped,
                "chunk_count": chunk_count,
                "token_usage": None,
            },
        )


def register_targets(registry: TargetRegistry) -> None:
    """Register QuizForge evaluation targets into a generic TargetRegistry."""
    registry.register(QuizForgePipelineTarget.name, QuizForgePipelineTarget)
