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
class NormalizeConfig:
    strip_headers_footers: bool = True
    stitch_broken_lines: bool = True
    merge_detached_answers: bool = True
    header_footer_min_repeat: int = 3


@dataclass(frozen=True)
class NormalizeReport:
    removed_control_chars: int = 0
    stripped_header_footer_lines: int = 0
    stripped_page_number_lines: int = 0
    stitched_lines: int = 0
    detached_answers_merged: int = 0
    detached_answers_unmatched: int = 0

    def to_dict(self) -> dict[str, int]:
        return {
            "removed_control_chars": self.removed_control_chars,
            "stripped_header_footer_lines": self.stripped_header_footer_lines,
            "stripped_page_number_lines": self.stripped_page_number_lines,
            "stitched_lines": self.stitched_lines,
            "detached_answers_merged": self.detached_answers_merged,
            "detached_answers_unmatched": self.detached_answers_unmatched,
        }


@dataclass(frozen=True)
class PipelineOptions:
    max_chars: int
    overlap: int
    concurrency: int
    rule_first: bool
    transport_retries: int
    validation_retries: int
    strip_headers_footers: bool = True
    stitch_broken_lines: bool = True
    merge_detached_answers: bool = True
    header_footer_min_repeat: int = 3

    @property
    def normalize_config(self) -> NormalizeConfig:
        return NormalizeConfig(
            strip_headers_footers=self.strip_headers_footers,
            stitch_broken_lines=self.stitch_broken_lines,
            merge_detached_answers=self.merge_detached_answers,
            header_footer_min_repeat=self.header_footer_min_repeat,
        )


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
    skipped_duplicate_count: int = 0


@dataclass(frozen=True)
class PipelineRunResult:
    canonical_text: str
    normalize_report: NormalizeReport
    total_chunks: int


class AssetSink(Protocol):
    def commit_chunk(self, result: ChunkResult) -> None: ...


class CanonicalAssetSink(AssetSink, Protocol):
    def save_canonical(self, canonical_text: str, report: NormalizeReport) -> None: ...


class ProgressCallback(Protocol):
    def __call__(self, stage: str, total_chunks: int | None = None) -> None: ...
