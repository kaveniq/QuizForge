import asyncio
import logging
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from quizforge.config import Settings
from quizforge.errors import QuizForgeError
from quizforge.ingestion.base_parser import ParserRegistry
from quizforge.ingestion.docx_parser import DocxParser
from quizforge.ingestion.llm_client import OpenAICompatibleClient
from quizforge.persistence.import_jobs import JobRemoved, SQLiteAssetSink
from quizforge.persistence.models import Document, ImportJob
from quizforge.persistence.repositories import backup_database
from quizforge.pipeline.contracts import BaseParser, LLMClientProtocol, PipelineOptions
from quizforge.pipeline.runner import CleaningPipeline

logger = logging.getLogger(__name__)


class ImportManager:
    def __init__(self, settings: Settings, factory: sessionmaker[Session]) -> None:
        self.settings = settings
        self.factory = factory
        self.semaphore = asyncio.Semaphore(settings.extraction_max_concurrency)
        self.tasks: set[asyncio.Task[None]] = set()
        self.options = PipelineOptions(
            settings.extract_chunk_chars, settings.extract_chunk_overlap,
            settings.extraction_max_concurrency, settings.extraction_rule_first,
            settings.extraction_llm_max_retries, settings.llm_max_retries,
            strip_headers_footers=settings.pipeline_strip_headers_footers,
            stitch_broken_lines=settings.pipeline_stitch_broken_lines,
            merge_detached_answers=settings.pipeline_merge_detached_answers,
            header_footer_min_repeat=settings.pipeline_header_footer_min_repeat,
        )

    def restore(self) -> None:
        parsers = ParserRegistry()
        parsers.register(DocxParser())
        with self.factory() as session:
            rows = session.execute(select(ImportJob.job_id, ImportJob.status, Document.file_path)
                                   .join(Document).where(ImportJob.status.in_(["queued", "running"]))).all()
        for job_id, status, file_path in rows:
            if status == "queued":
                path = self.settings.data_dir / file_path
                try:
                    parser = parsers.resolve(path)
                except QuizForgeError as error:
                    SQLiteAssetSink(self.factory, job_id).finish(error.message)
                    continue
                self.submit(job_id, path, parser, OpenAICompatibleClient(self.settings))
            else:
                SQLiteAssetSink(self.factory, job_id).finish("服务意外中断，已保留完成的块")

    def submit(self, job_id: str, path: Path, parser: BaseParser, client: LLMClientProtocol) -> None:
        task = asyncio.create_task(self._run(job_id, path, parser, client))
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)

    async def close(self) -> None:
        if self.tasks:
            await asyncio.gather(*self.tasks)

    async def _run(self, job_id: str, path: Path, parser: BaseParser, client: LLMClientProtocol) -> None:
        sink = SQLiteAssetSink(self.factory, job_id)
        pipeline = CleaningPipeline(parser=parser, client=client, options=self.options,
                                    sink=sink, progress=sink.progress, semaphore=self.semaphore)
        message = None
        try:
            await pipeline.run(path)
        except (Exception, asyncio.CancelledError) as error:
            message = error.message if isinstance(error, QuizForgeError) else "导入中断，已保留完成的块"
            logger.warning("后台导入中断", extra={"fields": {"job_id": job_id, "exception": type(error).__name__}})
        try:
            created = await asyncio.to_thread(sink.finish, message)
            logger.info("结束后台导入", extra={"fields": {"job_id": job_id}})
            if created:
                with self.factory() as session:
                    engine = session.get_bind().engine
                if engine.url.database not in (None, "", ":memory:") and engine.url.query.get("mode") != "memory":
                    await asyncio.to_thread(backup_database, engine, self.settings)
        except JobRemoved:
            pass
        except Exception as error:
            logger.error("后台导入收尾失败", extra={"fields": {"job_id": job_id, "exception": type(error).__name__}})
