"""Generic, zero-business-coupling Eval Harness core package."""

from eval_harness.dataset import (
    SUPPORTED_EXTENSIONS,
    filter_cases_by_tags,
    generate_manifest,
    load_dataset,
)
from eval_harness.graders import (
    BaseGrader,
    BaseLLMJudgeGrader,
    CanonicalQualityGrader,
    ExecutionGrader,
    FailureRateGrader,
    QuestionCountGrader,
    SpotCheckGrader,
    default_graders,
)
from eval_harness.reporter import compare_runs, format_terminal_summary, render_html_report
from eval_harness.runner import EvalRunner, get_git_sha, save_run_record
from eval_harness.schema import (
    SCHEMA_VERSION,
    CaseDiff,
    CaseRunRecord,
    DiffReport,
    EvalCase,
    ExpectedSpec,
    GradeResult,
    RunRecord,
    SpotCheck,
    TagDiff,
    TagSummary,
    TargetResult,
)
from eval_harness.target import BaseEvalTarget, TargetRegistry

__all__ = [
    "SCHEMA_VERSION",
    "SUPPORTED_EXTENSIONS",
    "BaseEvalTarget",
    "BaseGrader",
    "BaseLLMJudgeGrader",
    "CanonicalQualityGrader",
    "CaseDiff",
    "CaseRunRecord",
    "DiffReport",
    "EvalCase",
    "EvalRunner",
    "ExecutionGrader",
    "ExpectedSpec",
    "FailureRateGrader",
    "GradeResult",
    "QuestionCountGrader",
    "RunRecord",
    "SpotCheck",
    "SpotCheckGrader",
    "TagDiff",
    "TagSummary",
    "TargetRegistry",
    "TargetResult",
    "compare_runs",
    "default_graders",
    "filter_cases_by_tags",
    "format_terminal_summary",
    "generate_manifest",
    "get_git_sha",
    "load_dataset",
    "render_html_report",
    "save_run_record",
]
