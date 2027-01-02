from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal, Protocol

from quizforge.domain.schemas import QuestionCandidate, RecognizedQuestion


class BaseParser(Protocol):
    def parse(self, file_path: Path) -> str: ...


class LLMClientProtocol(Protocol):
    def extract(self, text: str, validation_error: str | None = None) -> str: ...


class TransientExtractionError(Exception):
    """Adapter signal for a retryable provider or connection error."""


@dataclass(frozen=True)
class PipelineOptions:
    max_chars: int
    overlap: int
    concurrency: int
    rule_first: bool
    transport_retries: int
    validation_retries: int


@dataclass(frozen=True)
class CleanedQuestion:
    candidate: QuestionCandidate
    source_excerpt: str
    extraction_source: Literal["rule", "llm"]
    content_hash: str


@dataclass(frozen=True)
class FailedExtractionItem:
    reason: str
    source_excerpt: str
    recognized: RecognizedQuestion | None = None


@dataclass
class ChunkResult:
    index: int
    questions: list[CleanedQuestion] = field(default_factory=list)
    failures: list[FailedExtractionItem] = field(default_factory=list)


class AssetSink(Protocol):
    def commit_chunk(self, result: ChunkResult) -> None: ...


class ProgressCallback(Protocol):
    def __call__(self, stage: str, total_chunks: int | None = None) -> None: ...
