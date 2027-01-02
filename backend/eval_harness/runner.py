"""Batch execution engine, aggregation, and immutable RunRecord persistence."""

from __future__ import annotations

import logging
import subprocess
from collections import Counter, defaultdict
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from time import perf_counter
from typing import Any
from uuid import uuid4

from eval_harness.graders import BaseGrader, default_graders
from eval_harness.schema import (
    SCHEMA_VERSION,
    CaseRunRecord,
    EvalCase,
    GradeResult,
    RunRecord,
    TagSummary,
    TargetResult,
)
from eval_harness.target import BaseEvalTarget

logger = logging.getLogger(__name__)

_CANONICAL_PREVIEW_LIMIT = 1200
_SAMPLE_FAILURES_LIMIT = 10


def get_git_sha(cwd: Path | None = None) -> str:
    """Return short git HEAD SHA, gracefully falling back to 'unknown'."""
    try:
        completed = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=str(cwd) if cwd is not None else None,
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        sha = completed.stdout.strip()
        if completed.returncode == 0 and sha:
            return sha
    except (OSError, subprocess.SubprocessError):
        pass
    return "unknown"


def _sanitize_failure_sample(item: Any) -> dict[str, Any]:
    if isinstance(item, dict):
        reason = str(item.get("reason", ""))
        excerpt = str(item.get("source_excerpt") or item.get("excerpt") or "")[:200]
        return {"reason": reason, "excerpt": excerpt}
    return {"reason": str(item)[:200], "excerpt": ""}


def _build_output_summary(result: TargetResult) -> dict[str, Any]:
    output = result.output or {}
    canonical = output.get("canonical_text")
    canonical_str = canonical if isinstance(canonical, str) else ""
    cleaning = output.get("cleaning_summary")
    cleaning_dict = dict(cleaning) if isinstance(cleaning, dict) else {}
    raw_failures = output.get("failures")
    sample_failures = (
        [_sanitize_failure_sample(item) for item in raw_failures[:_SAMPLE_FAILURES_LIMIT]]
        if isinstance(raw_failures, list)
        else []
    )
    raw_questions = output.get("questions")
    type_counts: dict[str, int] = {}
    if isinstance(raw_questions, list):
        type_counts = dict(
            Counter(
                str(q.get("type", "unknown")) for q in raw_questions if isinstance(q, dict)
            )
        )
    return {
        "cleaning_summary": cleaning_dict,
        "canonical_text_preview": canonical_str[:_CANONICAL_PREVIEW_LIMIT],
        "canonical_text_length": len(canonical_str),
        "sample_failures": sample_failures,
        "question_type_counts": type_counts,
    }


def _int_metric(metrics: dict[str, Any], key: str) -> int:
    value = metrics.get(key, 0)
    return int(value) if isinstance(value, (int, float)) else 0


def _float_metric(metrics: dict[str, Any], key: str) -> float:
    value = metrics.get(key, 0.0)
    return float(value) if isinstance(value, (int, float)) else 0.0


def _compute_tag_summaries(cases: Sequence[CaseRunRecord]) -> list[TagSummary]:
    grouped: dict[str, list[CaseRunRecord]] = defaultdict(list)
    for case in cases:
        tags = case.tags if case.tags else ["untagged"]
        for tag in dict.fromkeys(tags):
            grouped[tag].append(case)

    summaries: list[TagSummary] = []
    for tag in sorted(grouped):
        bucket = grouped[tag]
        count = len(bucket)
        passed_count = sum(1 for item in bucket if item.passed)
        avg_score = sum(item.overall_score for item in bucket) / count if count else 0.0
        total_questions = sum(_int_metric(item.metrics, "question_count") for item in bucket)
        total_failures = sum(_int_metric(item.metrics, "failure_count") for item in bucket)
        summaries.append(
            TagSummary(
                tag=tag,
                case_count=count,
                passed_count=passed_count,
                pass_rate=round(passed_count / count, 4) if count else 0.0,
                avg_score=round(avg_score, 4),
                total_questions=total_questions,
                total_failures=total_failures,
            )
        )
    return summaries


def _compute_overall_summary(cases: Sequence[CaseRunRecord]) -> dict[str, Any]:
    total = len(cases)
    passed = sum(1 for item in cases if item.passed)
    errors = sum(1 for item in cases if item.status != "ok")
    avg_score = sum(item.overall_score for item in cases) / total if total else 0.0
    return {
        "total_cases": total,
        "passed_cases": passed,
        "failed_cases": total - passed,
        "error_cases": errors,
        "pass_rate": round(passed / total, 4) if total else 0.0,
        "avg_score": round(avg_score, 4),
        "total_questions": sum(_int_metric(item.metrics, "question_count") for item in cases),
        "total_failures": sum(_int_metric(item.metrics, "failure_count") for item in cases),
        "total_rule_questions": sum(_int_metric(item.metrics, "rule_count") for item in cases),
        "total_llm_questions": sum(_int_metric(item.metrics, "llm_count") for item in cases),
        "total_duplicate_skipped": sum(
            _int_metric(item.metrics, "duplicate_skipped_count") for item in cases
        ),
        "total_duration_ms": round(
            sum(_float_metric(item.metrics, "duration_ms") for item in cases), 2
        ),
    }


def save_run_record(record: RunRecord, output_dir: Path) -> Path:
    """Save an immutable RunRecord JSON artifact into output_dir."""
    dest_dir = Path(output_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)
    return record.save(dest_dir / f"{record.run_id}.json")


class EvalRunner:
    """Executes an evaluation suite against a target and a pluggable grader chain."""

    def __init__(
        self,
        target: BaseEvalTarget,
        graders: Sequence[BaseGrader] | None = None,
        *,
        concurrency: int = 1,
        mode: str = "offline",
        dataset_path: str = "",
        app_version: str | None = None,
        git_sha: str | None = None,
    ) -> None:
        if concurrency < 1:
            raise ValueError("concurrency 必须大于等于 1")
        self.target = target
        self.graders: list[BaseGrader] = list(graders) if graders is not None else default_graders()
        self.concurrency = concurrency
        self.mode = mode
        self.dataset_path = dataset_path
        self.app_version = app_version
        self.git_sha = git_sha

    def _run_single(self, case: EvalCase) -> CaseRunRecord:
        started_at = perf_counter()
        try:
            result = self.target.run(case)
        except Exception as exc:
            elapsed_ms = round((perf_counter() - started_at) * 1000, 2)
            logger.warning(
                "测评样本执行异常，已隔离",
                extra={"fields": {"case_id": case.id, "exception": type(exc).__name__}},
            )
            result = TargetResult(
                case_id=case.id,
                status="error",
                output={},
                metrics={"duration_ms": elapsed_ms, "question_count": 0, "failure_count": 0},
                error_message=f"{type(exc).__name__}: {exc}",
            )

        if "duration_ms" not in result.metrics:
            result.metrics["duration_ms"] = round((perf_counter() - started_at) * 1000, 2)

        grades: list[GradeResult] = []
        for grader in self.graders:
            try:
                grades.append(grader.grade(case, result))
            except Exception as exc:
                logger.warning(
                    "打分器执行异常，已隔离",
                    extra={
                        "fields": {
                            "case_id": case.id,
                            "grader": grader.name,
                            "exception": type(exc).__name__,
                        }
                    },
                )
                grades.append(
                    GradeResult(
                        grader_name=grader.name,
                        passed=False,
                        score=0.0,
                        reason=f"打分器异常: {type(exc).__name__}: {exc}",
                    )
                )

        overall_score = (
            round(sum(grade.score for grade in grades) / len(grades), 4) if grades else 0.0
        )
        passed = result.status == "ok" and all(grade.passed for grade in grades)

        return CaseRunRecord(
            case_id=case.id,
            input_path=case.input_path,
            tags=list(case.tags),
            status=result.status,
            overall_score=overall_score,
            passed=passed,
            metrics=dict(result.metrics),
            grades=grades,
            output_summary=_build_output_summary(result),
            error_message=result.error_message,
        )

    def run(
        self,
        cases: Sequence[EvalCase],
        *,
        output_dir: Path | None = None,
    ) -> RunRecord:
        now = datetime.now(timezone.utc)
        run_id = f"run-{now.strftime('%Y%m%d-%H%M%S')}-{uuid4().hex[:8]}"

        if self.concurrency == 1 or len(cases) <= 1:
            case_records = [self._run_single(case) for case in cases]
        else:
            with ThreadPoolExecutor(max_workers=min(self.concurrency, len(cases))) as pool:
                case_records = list(pool.map(self._run_single, cases))

        config_snapshot = self.target.get_config_snapshot()
        resolved_version = (
            self.app_version
            if self.app_version is not None
            else self.target.get_app_version()
        )
        record = RunRecord(
            schema_version=SCHEMA_VERSION,
            run_id=run_id,
            created_at=now.isoformat(),
            git_sha=self.git_sha if self.git_sha is not None else get_git_sha(),
            app_version=resolved_version,
            target_name=self.target.name,
            mode=self.mode,
            dataset_path=self.dataset_path,
            config_snapshot=config_snapshot,
            overall_summary=_compute_overall_summary(case_records),
            tag_summaries=_compute_tag_summaries(case_records),
            cases=case_records,
        )

        if output_dir is not None:
            save_run_record(record, output_dir)

        return record
