import asyncio
import json
import re
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass
from math import isfinite
from pathlib import Path
from typing import Literal

from quizforge.domain.answer_format import normalize_blank_placeholders
from quizforge.domain.schemas import QuestionCandidate, RecognizedQuestion

from .contracts import (
    AssetSink, BaseParser, ChunkResult, CleanedQuestion, FailedExtractionItem, LLMClientProtocol,
    NormalizeConfig, NormalizeReport, PipelineOptions, PipelineRunResult, ProgressCallback,
    TransientExtractionError,
)
from .rules import parse_rule
from .text import NUMBER, Fragment, NormalizeOutput, chunk, normalize, normalize_document
from .validate import validate

Item = CleanedQuestion | FailedExtractionItem


@dataclass(frozen=True)
class Stages:
    rule: Callable[[str], QuestionCandidate | None] = parse_rule
    validate: Callable[[object, Literal["rule", "llm"], str], Item] = validate
    normalize: Callable[[str], list[Fragment]] = normalize
    normalize_document: Callable[[str, NormalizeConfig | None], NormalizeOutput] | None = None
    chunk: Callable[[list[Fragment], int, int], list[list[Fragment]]] = chunk


def _match_text(text: str) -> str:
    return " ".join(normalize_blank_placeholders(unicodedata.normalize("NFKC", text)).split()).casefold()


def _extract_digits(value: object) -> str:
    if not isinstance(value, str):
        return ""
    match = re.search(r"\d+", unicodedata.normalize("NFKC", value))
    return match.group(0) if match else ""


def _locate(raw: object, parts: list[Fragment]) -> int | None:
    if isinstance(raw, dict):
        stem, number = raw.get("stem"), raw.get("question_no")
        if isinstance(stem, str) and stem.strip():
            needle = _match_text(stem)
            for i, part in enumerate(parts):
                if needle and needle in _match_text(part.text):
                    return i
        digits = _extract_digits(number)
        if digits:
            for i, part in enumerate(parts):
                match = NUMBER.match(part.text)
                if match and digits in match.groups():
                    return i
    return 0 if len(parts) == 1 else None


def _read_items(raw: str, parts: list[Fragment], stages: Stages) -> tuple[list[tuple[int, Item]], list[str], int]:
    def finite(value: str) -> float:
        number = float(value)
        if not isfinite(number):
            raise ValueError("JSON 数值超出范围")
        return number

    payload = json.loads(raw, parse_constant=finite, parse_float=finite)
    if not isinstance(payload, dict) or not all(isinstance(payload.get(k), list) for k in ("questions", "skipped")):
        raise ValueError("questions 和 skipped 必须是数组")
    items: list[tuple[int, Item]] = []
    invalid_reasons: list[str] = []
    valid_questions = 0
    covered: set[int] = set()
    original = "\n".join(p.original for p in parts)
    for key in ("questions", "skipped"):
        for candidate in payload[key]:
            i = _locate(candidate, parts)
            excerpt = parts[i].original if i is not None else original
            result: Item
            if key == "questions":
                result = stages.validate(candidate, "llm", excerpt)
                if isinstance(result, CleanedQuestion):
                    valid_questions += 1
                else:
                    invalid_reasons.append(result.reason)
            else:
                fields = candidate if isinstance(candidate, dict) else {}
                raw_reason = fields.get("reason")
                skip_reason = raw_reason.strip() if isinstance(raw_reason, str) and raw_reason.strip() else "模型跳过片段"
                result = FailedExtractionItem(
                    skip_reason, excerpt, RecognizedQuestion.model_validate(fields),
                )
            items.append((i if i is not None else 0, result))
            if i is not None:
                covered.add(i)
    for i, part in enumerate(parts):
        if i not in covered and (not items or NUMBER.match(part.text)):
            items.append((i, FailedExtractionItem("模型未返回该片段的题目", part.original)))
    return items, invalid_reasons, valid_questions


class CleaningPipeline:
    def __init__(
        self, *, parser: BaseParser, client: LLMClientProtocol, options: PipelineOptions,
        sink: AssetSink, progress: ProgressCallback, semaphore: asyncio.Semaphore,
        stages: Stages = Stages(),
    ) -> None:
        self.parser, self.client, self.options = parser, client, options
        self.sink, self.progress, self.semaphore, self.stages = sink, progress, semaphore, stages

    def _run_normalize(self, text: str) -> NormalizeOutput:
        if self.stages.normalize_document is not None:
            return self.stages.normalize_document(text, self.options.normalize_config)
        if self.stages.normalize is normalize:
            return normalize_document(text, self.options.normalize_config)
        fragments = self.stages.normalize(text)
        canonical = "\n\n".join(fragment.text for fragment in fragments if fragment.text.strip())
        return NormalizeOutput(fragments=fragments, canonical_text=canonical, report=NormalizeReport())

    async def run(self, path: Path) -> PipelineRunResult:
        await asyncio.to_thread(self.progress, "parse")
        text = await asyncio.to_thread(self.parser.parse, path)
        await asyncio.to_thread(self.progress, "normalize")
        normalized = await asyncio.to_thread(self._run_normalize, text)
        save_canonical = getattr(self.sink, "save_canonical", None)
        if callable(save_canonical):
            await asyncio.to_thread(save_canonical, normalized.canonical_text, normalized.report)
        await asyncio.to_thread(self.progress, "chunk")
        chunks = await asyncio.to_thread(
            self.stages.chunk, normalized.fragments, self.options.max_chars, self.options.overlap
        )
        if not chunks:
            chunks = [[Fragment("", text)]]
        await asyncio.to_thread(self.progress, "extract", len(chunks))
        pending = iter(enumerate(chunks))

        async def worker() -> None:
            for index, fragments in pending:
                result = await self.extract(index, fragments)
                await asyncio.to_thread(self.sink.commit_chunk, result)

        async with asyncio.TaskGroup() as group:
            for _ in range(min(self.options.concurrency, len(chunks))):
                group.create_task(worker())

        return PipelineRunResult(
            canonical_text=normalized.canonical_text,
            normalize_report=normalized.report,
            total_chunks=len(chunks),
        )

    async def extract(self, index: int, parts: list[Fragment]) -> ChunkResult:
        found: list[tuple[int, Item]] = []
        remaining: list[int] = []
        for i, part in enumerate(parts):
            candidate = self.stages.rule(part.text) if self.options.rule_first else None
            if candidate is not None:
                item = self.stages.validate(candidate, "rule", part.original)
                if isinstance(item, CleanedQuestion):
                    found.append((i, item))
                    continue
            if part.text:
                remaining.append(i)
            else:
                found.append((i, FailedExtractionItem("文档没有可抽取文本", part.original)))
        if remaining:
            for j, extracted in await self._fallback([parts[i] for i in remaining]):
                found.append((remaining[j], extracted))
        result = ChunkResult(index)
        for _, item in sorted(found, key=lambda pair: pair[0]):
            if isinstance(item, CleanedQuestion):
                result.questions.append(item)
            else:
                result.failures.append(item)
        return result

    async def _fallback(self, parts: list[Fragment]) -> list[tuple[int, Item]]:
        text = "\n".join(p.text for p in parts)
        reason: str | None = None
        for attempt in range(self.options.validation_retries + 1):
            try:
                raw = await self._call(text, reason)
            except Exception as error:
                reason = getattr(error, "message", None) or "模型服务调用失败"
                break
            try:
                items, invalid, valid_questions = _read_items(raw, parts, self.stages)
            except (ValueError, RecursionError):
                reason = "模型返回了无效的抽取结构"
                continue
            if valid_questions or not invalid or attempt == self.options.validation_retries:
                return items
            reason = "；".join(dict.fromkeys(invalid))
        return [(i, FailedExtractionItem(reason or "抽取失败", part.original)) for i, part in enumerate(parts)]

    async def _call(self, text: str, reason: str | None) -> str:
        for attempt in range(self.options.transport_retries + 1):
            try:
                async with self.semaphore:
                    return await asyncio.to_thread(self._extract_sync, text, reason)
            except (TransientExtractionError, TimeoutError, ConnectionError):
                if attempt >= self.options.transport_retries:
                    raise
                await asyncio.sleep(2 ** attempt)
        raise AssertionError("重试次数必须非负")

    def _extract_sync(self, text: str, reason: str | None) -> str:
        try:
            return self.client.extract(text, reason)
        except StopIteration as error:
            # asyncio Futures cannot transport StopIteration across a thread boundary.
            raise ValueError("模型适配器未返回结果") from error
