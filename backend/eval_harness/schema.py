"""Pure-stdlib data contracts for the generic Eval Harness."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

SCHEMA_VERSION = "1.0"


def _clamp_score(value: float) -> float:
    return round(max(0.0, min(1.0, float(value))), 4)


@dataclass
class SpotCheck:
    stem_contains: str
    expected_answer: str | None = None
    expected_type: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "stem_contains": self.stem_contains,
            "expected_answer": self.expected_answer,
            "expected_type": self.expected_type,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> SpotCheck:
        expected_answer = data.get("expected_answer")
        if expected_answer is not None and not isinstance(expected_answer, str):
            expected_answer = json.dumps(expected_answer, ensure_ascii=False)
        expected_type = data.get("expected_type")
        return cls(
            stem_contains=str(data["stem_contains"]),
            expected_answer=expected_answer,
            expected_type=str(expected_type) if expected_type is not None else None,
        )


@dataclass
class ExpectedSpec:
    expected_question_count: int | None = None
    min_questions: int | None = None
    max_questions: int | None = None
    max_failures: int | None = None
    max_failure_rate: float | None = None
    expected_types: dict[str, int] | None = None
    spot_checks: list[SpotCheck] = field(default_factory=list)
    golden_questions: list[dict[str, Any]] | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "expected_question_count": self.expected_question_count,
            "min_questions": self.min_questions,
            "max_questions": self.max_questions,
            "max_failures": self.max_failures,
            "max_failure_rate": self.max_failure_rate,
            "expected_types": dict(self.expected_types) if self.expected_types is not None else None,
            "spot_checks": [item.to_dict() for item in self.spot_checks],
            "golden_questions": (
                list(self.golden_questions) if self.golden_questions is not None else None
            ),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> ExpectedSpec | None:
        if data is None:
            return None
        raw_types = data.get("expected_types")
        expected_types = (
            {str(k): int(v) for k, v in raw_types.items()}
            if isinstance(raw_types, dict)
            else None
        )
        raw_checks = data.get("spot_checks") or []
        spot_checks = [
            SpotCheck.from_dict(item) for item in raw_checks if isinstance(item, dict)
        ]
        raw_golden = data.get("golden_questions")
        golden_questions = (
            [dict(item) for item in raw_golden if isinstance(item, dict)]
            if isinstance(raw_golden, list)
            else None
        )
        return cls(
            expected_question_count=(
                int(data["expected_question_count"])
                if data.get("expected_question_count") is not None
                else None
            ),
            min_questions=(
                int(data["min_questions"]) if data.get("min_questions") is not None else None
            ),
            max_questions=(
                int(data["max_questions"]) if data.get("max_questions") is not None else None
            ),
            max_failures=(
                int(data["max_failures"]) if data.get("max_failures") is not None else None
            ),
            max_failure_rate=(
                float(data["max_failure_rate"])
                if data.get("max_failure_rate") is not None
                else None
            ),
            expected_types=expected_types,
            spot_checks=spot_checks,
            golden_questions=golden_questions,
        )


@dataclass
class EvalCase:
    id: str
    input_path: str | None = None
    input_data: Any = None
    tags: list[str] = field(default_factory=list)
    expected: ExpectedSpec | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "input_path": self.input_path,
            "input_data": self.input_data,
            "tags": list(self.tags),
            "expected": self.expected.to_dict() if self.expected is not None else None,
            "metadata": dict(self.metadata),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> EvalCase:
        raw_tags = data.get("tags") or []
        raw_meta = data.get("metadata") or {}
        return cls(
            id=str(data["id"]),
            input_path=str(data["input_path"]) if data.get("input_path") is not None else None,
            input_data=data.get("input_data"),
            tags=[str(tag) for tag in raw_tags],
            expected=ExpectedSpec.from_dict(data.get("expected")),
            metadata=dict(raw_meta) if isinstance(raw_meta, dict) else {},
        )


@dataclass
class TargetResult:
    case_id: str
    status: str
    output: dict[str, Any] = field(default_factory=dict)
    metrics: dict[str, Any] = field(default_factory=dict)
    error_message: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "case_id": self.case_id,
            "status": self.status,
            "output": dict(self.output),
            "metrics": dict(self.metrics),
            "error_message": self.error_message,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> TargetResult:
        return cls(
            case_id=str(data["case_id"]),
            status=str(data["status"]),
            output=dict(data.get("output") or {}),
            metrics=dict(data.get("metrics") or {}),
            error_message=(
                str(data["error_message"]) if data.get("error_message") is not None else None
            ),
        )


@dataclass
class GradeResult:
    grader_name: str
    passed: bool
    score: float
    reason: str
    details: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.score = _clamp_score(self.score)

    def to_dict(self) -> dict[str, Any]:
        return {
            "grader_name": self.grader_name,
            "passed": self.passed,
            "score": self.score,
            "reason": self.reason,
            "details": dict(self.details),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> GradeResult:
        return cls(
            grader_name=str(data["grader_name"]),
            passed=bool(data["passed"]),
            score=float(data["score"]),
            reason=str(data["reason"]),
            details=dict(data.get("details") or {}),
        )


@dataclass
class CaseRunRecord:
    case_id: str
    input_path: str | None
    tags: list[str]
    status: str
    overall_score: float
    passed: bool
    metrics: dict[str, Any]
    grades: list[GradeResult]
    output_summary: dict[str, Any]
    error_message: str | None = None

    def __post_init__(self) -> None:
        self.overall_score = _clamp_score(self.overall_score)

    def to_dict(self) -> dict[str, Any]:
        return {
            "case_id": self.case_id,
            "input_path": self.input_path,
            "tags": list(self.tags),
            "status": self.status,
            "overall_score": self.overall_score,
            "passed": self.passed,
            "metrics": dict(self.metrics),
            "grades": [grade.to_dict() for grade in self.grades],
            "output_summary": dict(self.output_summary),
            "error_message": self.error_message,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> CaseRunRecord:
        return cls(
            case_id=str(data["case_id"]),
            input_path=str(data["input_path"]) if data.get("input_path") is not None else None,
            tags=[str(tag) for tag in (data.get("tags") or [])],
            status=str(data["status"]),
            overall_score=float(data["overall_score"]),
            passed=bool(data["passed"]),
            metrics=dict(data.get("metrics") or {}),
            grades=[GradeResult.from_dict(item) for item in (data.get("grades") or [])],
            output_summary=dict(data.get("output_summary") or {}),
            error_message=(
                str(data["error_message"]) if data.get("error_message") is not None else None
            ),
        )


@dataclass
class TagSummary:
    tag: str
    case_count: int
    passed_count: int
    pass_rate: float
    avg_score: float
    total_questions: int
    total_failures: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "tag": self.tag,
            "case_count": self.case_count,
            "passed_count": self.passed_count,
            "pass_rate": round(self.pass_rate, 4),
            "avg_score": round(self.avg_score, 4),
            "total_questions": self.total_questions,
            "total_failures": self.total_failures,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> TagSummary:
        return cls(
            tag=str(data["tag"]),
            case_count=int(data["case_count"]),
            passed_count=int(data["passed_count"]),
            pass_rate=float(data["pass_rate"]),
            avg_score=float(data["avg_score"]),
            total_questions=int(data["total_questions"]),
            total_failures=int(data["total_failures"]),
        )


@dataclass
class RunRecord:
    schema_version: str = SCHEMA_VERSION
    run_id: str = ""
    created_at: str = ""
    git_sha: str = "unknown"
    app_version: str = "unknown"
    target_name: str = ""
    mode: str = ""
    dataset_path: str = ""
    config_snapshot: dict[str, Any] = field(default_factory=dict)
    overall_summary: dict[str, Any] = field(default_factory=dict)
    tag_summaries: list[TagSummary] = field(default_factory=list)
    cases: list[CaseRunRecord] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "run_id": self.run_id,
            "created_at": self.created_at,
            "git_sha": self.git_sha,
            "app_version": self.app_version,
            "target_name": self.target_name,
            "mode": self.mode,
            "dataset_path": self.dataset_path,
            "config_snapshot": dict(self.config_snapshot),
            "overall_summary": dict(self.overall_summary),
            "tag_summaries": [item.to_dict() for item in self.tag_summaries],
            "cases": [case.to_dict() for case in self.cases],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> RunRecord:
        return cls(
            schema_version=str(data.get("schema_version", SCHEMA_VERSION)),
            run_id=str(data.get("run_id", "")),
            created_at=str(data.get("created_at", "")),
            git_sha=str(data.get("git_sha", "unknown")),
            app_version=str(data.get("app_version", "unknown")),
            target_name=str(data.get("target_name", "")),
            mode=str(data.get("mode", "")),
            dataset_path=str(data.get("dataset_path", "")),
            config_snapshot=dict(data.get("config_snapshot") or {}),
            overall_summary=dict(data.get("overall_summary") or {}),
            tag_summaries=[
                TagSummary.from_dict(item) for item in (data.get("tag_summaries") or [])
            ],
            cases=[CaseRunRecord.from_dict(item) for item in (data.get("cases") or [])],
        )

    def to_json(self, *, indent: int = 2) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False, indent=indent)

    @classmethod
    def from_json(cls, payload: str) -> RunRecord:
        data = json.loads(payload)
        if not isinstance(data, dict):
            raise ValueError("RunRecord JSON 必须是对象")
        return cls.from_dict(data)

    def save(self, path: Path) -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(self.to_json(), encoding="utf-8")
        return path

    @classmethod
    def load(cls, path: Path) -> RunRecord:
        return cls.from_json(path.read_text(encoding="utf-8"))


@dataclass
class CaseDiff:
    case_id: str
    status: str  # "improved" | "regressed" | "unchanged" | "added" | "removed"
    tags: list[str] = field(default_factory=list)
    baseline_score: float | None = None
    candidate_score: float | None = None
    score_delta: float | None = None
    baseline_passed: bool | None = None
    candidate_passed: bool | None = None
    baseline_questions: int | None = None
    candidate_questions: int | None = None
    question_delta: int | None = None
    baseline_failures: int | None = None
    candidate_failures: int | None = None
    failure_delta: int | None = None
    baseline_duration_ms: float | None = None
    candidate_duration_ms: float | None = None
    duration_delta_ms: float | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "case_id": self.case_id,
            "status": self.status,
            "tags": list(self.tags),
            "baseline_score": self.baseline_score,
            "candidate_score": self.candidate_score,
            "score_delta": self.score_delta,
            "baseline_passed": self.baseline_passed,
            "candidate_passed": self.candidate_passed,
            "baseline_questions": self.baseline_questions,
            "candidate_questions": self.candidate_questions,
            "question_delta": self.question_delta,
            "baseline_failures": self.baseline_failures,
            "candidate_failures": self.candidate_failures,
            "failure_delta": self.failure_delta,
            "baseline_duration_ms": self.baseline_duration_ms,
            "candidate_duration_ms": self.candidate_duration_ms,
            "duration_delta_ms": self.duration_delta_ms,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> CaseDiff:
        return cls(
            case_id=str(data["case_id"]),
            status=str(data["status"]),
            tags=[str(tag) for tag in (data.get("tags") or [])],
            baseline_score=(
                float(data["baseline_score"]) if data.get("baseline_score") is not None else None
            ),
            candidate_score=(
                float(data["candidate_score"]) if data.get("candidate_score") is not None else None
            ),
            score_delta=(
                float(data["score_delta"]) if data.get("score_delta") is not None else None
            ),
            baseline_passed=(
                bool(data["baseline_passed"]) if data.get("baseline_passed") is not None else None
            ),
            candidate_passed=(
                bool(data["candidate_passed"]) if data.get("candidate_passed") is not None else None
            ),
            baseline_questions=(
                int(data["baseline_questions"])
                if data.get("baseline_questions") is not None
                else None
            ),
            candidate_questions=(
                int(data["candidate_questions"])
                if data.get("candidate_questions") is not None
                else None
            ),
            question_delta=(
                int(data["question_delta"]) if data.get("question_delta") is not None else None
            ),
            baseline_failures=(
                int(data["baseline_failures"])
                if data.get("baseline_failures") is not None
                else None
            ),
            candidate_failures=(
                int(data["candidate_failures"])
                if data.get("candidate_failures") is not None
                else None
            ),
            failure_delta=(
                int(data["failure_delta"]) if data.get("failure_delta") is not None else None
            ),
            baseline_duration_ms=(
                float(data["baseline_duration_ms"])
                if data.get("baseline_duration_ms") is not None
                else None
            ),
            candidate_duration_ms=(
                float(data["candidate_duration_ms"])
                if data.get("candidate_duration_ms") is not None
                else None
            ),
            duration_delta_ms=(
                float(data["duration_delta_ms"])
                if data.get("duration_delta_ms") is not None
                else None
            ),
        )


@dataclass
class TagDiff:
    tag: str
    baseline_avg_score: float | None = None
    candidate_avg_score: float | None = None
    score_delta: float | None = None
    baseline_pass_rate: float | None = None
    candidate_pass_rate: float | None = None
    pass_rate_delta: float | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "tag": self.tag,
            "baseline_avg_score": self.baseline_avg_score,
            "candidate_avg_score": self.candidate_avg_score,
            "score_delta": self.score_delta,
            "baseline_pass_rate": self.baseline_pass_rate,
            "candidate_pass_rate": self.candidate_pass_rate,
            "pass_rate_delta": self.pass_rate_delta,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> TagDiff:
        return cls(
            tag=str(data["tag"]),
            baseline_avg_score=(
                float(data["baseline_avg_score"])
                if data.get("baseline_avg_score") is not None
                else None
            ),
            candidate_avg_score=(
                float(data["candidate_avg_score"])
                if data.get("candidate_avg_score") is not None
                else None
            ),
            score_delta=(
                float(data["score_delta"]) if data.get("score_delta") is not None else None
            ),
            baseline_pass_rate=(
                float(data["baseline_pass_rate"])
                if data.get("baseline_pass_rate") is not None
                else None
            ),
            candidate_pass_rate=(
                float(data["candidate_pass_rate"])
                if data.get("candidate_pass_rate") is not None
                else None
            ),
            pass_rate_delta=(
                float(data["pass_rate_delta"])
                if data.get("pass_rate_delta") is not None
                else None
            ),
        )


@dataclass
class DiffReport:
    baseline_run_id: str
    candidate_run_id: str
    baseline_git_sha: str
    candidate_git_sha: str
    improved_count: int
    regressed_count: int
    unchanged_count: int
    added_count: int
    removed_count: int
    overall_score_delta: float
    overall_pass_rate_delta: float
    tag_diffs: list[TagDiff] = field(default_factory=list)
    case_diffs: list[CaseDiff] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "baseline_run_id": self.baseline_run_id,
            "candidate_run_id": self.candidate_run_id,
            "baseline_git_sha": self.baseline_git_sha,
            "candidate_git_sha": self.candidate_git_sha,
            "improved_count": self.improved_count,
            "regressed_count": self.regressed_count,
            "unchanged_count": self.unchanged_count,
            "added_count": self.added_count,
            "removed_count": self.removed_count,
            "overall_score_delta": round(self.overall_score_delta, 4),
            "overall_pass_rate_delta": round(self.overall_pass_rate_delta, 4),
            "tag_diffs": [item.to_dict() for item in self.tag_diffs],
            "case_diffs": [item.to_dict() for item in self.case_diffs],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> DiffReport:
        return cls(
            baseline_run_id=str(data["baseline_run_id"]),
            candidate_run_id=str(data["candidate_run_id"]),
            baseline_git_sha=str(data.get("baseline_git_sha", "unknown")),
            candidate_git_sha=str(data.get("candidate_git_sha", "unknown")),
            improved_count=int(data["improved_count"]),
            regressed_count=int(data["regressed_count"]),
            unchanged_count=int(data["unchanged_count"]),
            added_count=int(data["added_count"]),
            removed_count=int(data["removed_count"]),
            overall_score_delta=float(data["overall_score_delta"]),
            overall_pass_rate_delta=float(data["overall_pass_rate_delta"]),
            tag_diffs=[TagDiff.from_dict(item) for item in (data.get("tag_diffs") or [])],
            case_diffs=[CaseDiff.from_dict(item) for item in (data.get("case_diffs") or [])],
        )

    def to_json(self, *, indent: int = 2) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False, indent=indent)
