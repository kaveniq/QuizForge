"""v0.6.0 independent QA: Eval Harness zero-intrusion, graders, runner, reporter XSS, QuizForge adapter."""

from __future__ import annotations

import ast
import json
import re
import subprocess
import sys
from abc import ABC
from pathlib import Path
from typing import Any

import pytest

import eval_harness
import quizforge.pipeline as pipeline_package
from eval_harness.cli import main as cli_main
from eval_harness.dataset import generate_manifest, load_dataset
from eval_harness.graders import (
    BaseLLMJudgeGrader,
    CanonicalQualityGrader,
    ExecutionGrader,
    FailureRateGrader,
    QuestionCountGrader,
    SpotCheckGrader,
    default_graders,
)
from eval_harness.reporter import compare_runs, render_html_report
from eval_harness.runner import EvalRunner
from eval_harness.schema import (
    CaseRunRecord,
    EvalCase,
    ExpectedSpec,
    GradeResult,
    RunRecord,
    SpotCheck,
    TagSummary,
    TargetResult,
)
from eval_harness.target import BaseEvalTarget
from quizforge.config import Settings
from quizforge.eval_adapter import QuizForgePipelineTarget, register_targets
from tests.helpers import make_docx

BACKEND_DIR = Path(__file__).resolve().parents[2]
EVAL_HARNESS_DIR = Path(eval_harness.__file__).parent
PIPELINE_DIR = Path(pipeline_package.__file__).parent
REPO_ROOT = BACKEND_DIR.parent

EVAL_FORBIDDEN_ROOTS = {"quizforge", "fastapi", "starlette", "sqlalchemy"}
PIPELINE_FORBIDDEN_ROOTS = {"fastapi", "starlette", "sqlalchemy"}

_XSS_PAYLOAD = "<script>alert(1)</script>"
_SECRET_PATTERNS = (
    re.compile(r"sk-[a-zA-Z0-9]{20,}"),
    re.compile(r"AKIA[0-9A-Z]{16}"),
    re.compile(r"-----BEGIN (?:RSA |EC )?PRIVATE KEY-----"),
)
_PRIVATE_PATH_MARKERS = (
    "D:\\QuizForge",
    "D:/QuizForge",
    "quizforge-eval-real",
)


def _imports(path: Path) -> list[tuple[int, str]]:
    found: list[tuple[int, str]] = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            found.extend((node.lineno, alias.name) for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            if node.level:
                pkg = "." * node.level + (module or "")
                found.append((node.lineno, pkg))
                continue
            found.append((node.lineno, module))
    return found


def _forbidden_violations(directory: Path, forbidden: set[str]) -> list[str]:
    violations: list[str] = []
    for path in sorted(directory.rglob("*.py")):
        for line, module in _imports(path):
            root = module.lstrip(".").split(".")[0]
            if root in forbidden:
                violations.append(f"{path.relative_to(BACKEND_DIR)}:{line} imports {module}")
    return violations


# --- Maker discipline & security audit (main..960e037) ---


def test_maker_did_not_modify_tests_dir_before_qa() -> None:
    result = subprocess.run(
        ["git", "diff", "main..960e037", "--", "backend/tests", "tests"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == ""


def test_v060_release_docs_and_version_files_present() -> None:
    assert (REPO_ROOT / "docs" / "11-eval-harness.md").is_file()
    readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    changelog = (REPO_ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    assert "0.6.0" in readme
    assert "v0.6.0" in changelog or "[v0.6.0]" in changelog


def test_branch_security_audit_main_to_head() -> None:
    diff = subprocess.run(
        ["git", "diff", "main..HEAD", "--name-only"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.splitlines()
    for rel in diff:
        path = REPO_ROOT / rel
        if not path.is_file():
            continue
        if path.suffix in {".db", ".docx", ".sqlite", ".sqlite3"}:
            pytest.fail(f"QA-B1: binary/db artifact in branch diff: {rel}")
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        for pattern in _SECRET_PATTERNS:
            assert pattern.search(text) is None, f"QA-B1: secret pattern in {rel}"
        for marker in _PRIVATE_PATH_MARKERS:
            assert marker not in text, f"QA-B1: private path marker in {rel}"

    log = subprocess.run(
        ["git", "log", "main..HEAD", "--format=%ae%n%ce"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.splitlines()
    for email in log:
        assert email.endswith("@users.noreply.github.com"), f"QA-B1: non-noreply commit email: {email}"


def test_env_example_exposes_eval_settings_without_hardcoded_secrets() -> None:
    example = (BACKEND_DIR / ".env.example").read_text(encoding="utf-8")
    assert "EVAL_DEFAULT_OUTPUT_DIR" in example
    assert "EVAL_DEFAULT_TARGET_MODULE" in example
    assert "LLM_API_KEY=" in example
    for line in example.splitlines():
        if "KEY" in line.upper() and "=" in line:
            _, val = line.split("=", 1)
            assert val.strip() in ("", '""', "''"), f"hardcoded secret in .env.example: {line}"


# --- AST zero-intrusion ---


def test_eval_harness_zero_quizforge_and_web_orm_imports() -> None:
    assert _forbidden_violations(EVAL_HARNESS_DIR, EVAL_FORBIDDEN_ROOTS) == []


def test_pipeline_still_zero_fastapi_starlette_sqlalchemy_imports() -> None:
    assert _forbidden_violations(PIPELINE_DIR, PIPELINE_FORBIDDEN_ROOTS) == []


# --- Dataset discovery, manifest, tag filter ---


def _write_synthetic_dataset(root: Path) -> None:
    tag_dir = root / "suite" / "tag-alpha"
    tag_dir.mkdir(parents=True)
    other = root / "suite" / "tag-beta"
    other.mkdir(parents=True)
    (tag_dir / "sample.txt").write_text("1. 题干？\nA. 甲\nB. 乙\n答案：A", encoding="utf-8")
    sidecar = tag_dir / "sample.expected.json"
    sidecar.write_text(
        json.dumps({"expected_question_count": 0, "spot_checks": []}, ensure_ascii=False),
        encoding="utf-8",
    )
    (other / "note.md").write_text("# markdown fixture\n", encoding="utf-8")
    docx_bytes = make_docx(
        ["1. 天空是蓝色。\nA. 对\nB. 错\n答案：对"],
    )
    (root / "top.docx").write_bytes(docx_bytes)


def test_dataset_auto_discovery_tags_and_sidecar(tmp_path: Path) -> None:
    root = tmp_path / "dataset"
    _write_synthetic_dataset(root)
    cases = load_dataset(root)
    ids = {c.id for c in cases}
    assert ids == {"suite/tag-alpha/sample", "suite/tag-beta/note", "top"}
    alpha = next(c for c in cases if c.id.endswith("sample"))
    assert alpha.tags == ["suite", "tag-alpha"]
    assert alpha.expected is not None

    filtered = load_dataset(root, tags=["tag-beta"])
    assert {c.id for c in filtered} == {"suite/tag-beta/note"}


def test_manifest_roundtrip_and_init_manifest(tmp_path: Path) -> None:
    root = tmp_path / "dataset"
    _write_synthetic_dataset(root)
    manifest_path = root / "manifest.json"
    payload = generate_manifest(root, output_path=manifest_path)
    assert manifest_path.is_file()
    assert len(payload["cases"]) == 3
    loaded = load_dataset(manifest_path)
    assert {c.id for c in loaded} == {item["id"] for item in payload["cases"]}


# --- Code graders ---


def _ok_result(
    *,
    questions: list[dict[str, Any]] | None = None,
    canonical: str = "canonical",
    failures: list[dict[str, Any]] | None = None,
) -> TargetResult:
    qs = questions if questions is not None else [{"stem": "题干", "type": "single_choice", "answer": "A"}]
    fails = failures if failures is not None else []
    return TargetResult(
        case_id="c1",
        status="ok",
        output={"questions": qs, "canonical_text": canonical, "failures": fails},
        metrics={
            "question_count": len(qs),
            "failure_count": len(fails),
        },
    )


def test_execution_grader_pass_and_fail() -> None:
    case = EvalCase(id="c1")
    assert ExecutionGrader().grade(case, _ok_result()).passed is True
    failed = TargetResult(case_id="c1", status="error", error_message="boom", output={}, metrics={})
    assert ExecutionGrader().grade(case, failed).passed is False


def test_question_count_grader_exact_and_range() -> None:
    grader = QuestionCountGrader()
    case = EvalCase(id="c1", expected=ExpectedSpec(expected_question_count=2))
    assert grader.grade(case, _ok_result(questions=[{}, {}])).passed is True
    assert grader.grade(case, _ok_result(questions=[{}])).passed is False

    range_case = EvalCase(id="c2", expected=ExpectedSpec(min_questions=1, max_questions=3))
    assert grader.grade(range_case, _ok_result(questions=[{}])).passed is True


def test_failure_rate_grader_thresholds() -> None:
    grader = FailureRateGrader()
    case = EvalCase(id="c1", expected=ExpectedSpec(max_failures=0, max_failure_rate=0.0))
    ok = _ok_result(failures=[])
    assert grader.grade(case, ok).passed is True
    bad = _ok_result(questions=[{}], failures=[{"reason": "x"}])
    assert grader.grade(case, bad).passed is False


def test_spot_check_grader_hit_mismatch_and_normalization() -> None:
    grader = SpotCheckGrader()
    questions = [
        {"stem": "1. 判断天空颜色。", "type": "judge", "answer": True},
        {"stem": "2. 选择红色？", "type": "single_choice", "answer": "B"},
    ]
    case = EvalCase(
        id="c1",
        expected=ExpectedSpec(
            spot_checks=[
                SpotCheck(stem_contains="天空", expected_type="judge", expected_answer="对"),
                SpotCheck(stem_contains="红色", expected_answer="b"),
            ]
        ),
    )
    assert grader.grade(case, _ok_result(questions=questions)).passed is True

    wrong = EvalCase(
        id="c2",
        expected=ExpectedSpec(
            spot_checks=[SpotCheck(stem_contains="红色", expected_answer="A")],
        ),
    )
    assert grader.grade(wrong, _ok_result(questions=questions)).passed is False


def test_canonical_quality_grader_detects_zero_width() -> None:
    grader = CanonicalQualityGrader()
    case = EvalCase(id="c1")
    good = _ok_result(canonical="干净文本")
    assert grader.grade(case, good).passed is True
    bad = _ok_result(canonical="脏\u200b文本", questions=[{"stem": "", "type": "x", "answer": "A"}])
    result = grader.grade(case, bad)
    assert result.passed is False
    assert result.details["zero_width_count"] >= 1


def test_base_llm_judge_grader_is_abstract_placeholder() -> None:
    assert issubclass(BaseLLMJudgeGrader, ABC)
    names = {type(g).__name__ for g in default_graders()}
    assert "ExecutionGrader" in names
    assert "BaseLLMJudgeGrader" not in names


# --- Runner: isolation, tags, metadata ---


class _SequenceTarget(BaseEvalTarget):
    name = "sequence-target"

    def __init__(self, explode_on: set[str] | None = None) -> None:
        self._explode_on = explode_on or set()

    def run(self, case: EvalCase) -> TargetResult:
        if case.id in self._explode_on:
            raise RuntimeError("isolated failure")
        return TargetResult(
            case_id=case.id,
            status="ok",
            output={
                "questions": [{"stem": case.id, "type": "single_choice", "answer": "A"}],
                "canonical_text": f"text-{case.id}",
            },
            metrics={"question_count": 1, "failure_count": 0, "duration_ms": 1.0},
        )

    def get_config_snapshot(self) -> dict[str, Any]:
        return {"app_version": "0.6.0-test", "mode": "offline", "flag": True}


def test_runner_isolates_target_exceptions_and_aggregates_tags(tmp_path: Path) -> None:
    cases = [
        EvalCase(id="ok-a", tags=["group-a"]),
        EvalCase(id="boom", tags=["group-a", "group-b"]),
        EvalCase(id="ok-b", tags=["group-b"]),
    ]
    runner = EvalRunner(
        _SequenceTarget(explode_on={"boom"}),
        concurrency=1,
        mode="offline",
        dataset_path=str(tmp_path),
        git_sha="deadbeef",
    )
    record = runner.run(cases, output_dir=tmp_path / "out")
    assert record.git_sha == "deadbeef"
    assert record.config_snapshot["flag"] is True
    assert len(record.cases) == 3
    boom = next(c for c in record.cases if c.case_id == "boom")
    assert boom.status == "error"
    assert boom.error_message is not None
    summaries = {s.tag: s for s in record.tag_summaries}
    assert summaries["group-a"].case_count == 2
    assert summaries["group-b"].case_count == 2
    assert (tmp_path / "out" / f"{record.run_id}.json").is_file()


# --- Diff + HTML XSS ---


def _minimal_case(
    case_id: str,
    *,
    score: float,
    passed: bool,
    tags: list[str] | None = None,
) -> CaseRunRecord:
    return CaseRunRecord(
        case_id=case_id,
        input_path=None,
        tags=tags or [],
        status="ok",
        overall_score=score,
        passed=passed,
        metrics={"question_count": 1, "failure_count": 0, "duration_ms": 1.0},
        grades=[],
        output_summary={},
    )


def test_compare_runs_classifies_improved_regressed_added_removed() -> None:
    baseline = RunRecord(
        run_id="base",
        created_at="t0",
        git_sha="aaa",
        app_version="0.6.0",
        target_name="t",
        mode="offline",
        dataset_path="d",
        overall_summary={"avg_score": 0.5, "pass_rate": 0.5},
        tag_summaries=[],
        cases=[
            _minimal_case("keep", score=0.5, passed=True),
            _minimal_case("gone", score=0.5, passed=True),
            _minimal_case("worse", score=0.9, passed=True),
            _minimal_case("better", score=0.2, passed=False),
        ],
    )
    candidate = RunRecord(
        run_id="cand",
        created_at="t1",
        git_sha="bbb",
        app_version="0.6.0",
        target_name="t",
        mode="offline",
        dataset_path="d",
        overall_summary={"avg_score": 0.6, "pass_rate": 0.75},
        tag_summaries=[],
        cases=[
            _minimal_case("keep", score=0.5, passed=True),
            _minimal_case("better", score=0.95, passed=True),
            _minimal_case("worse", score=0.1, passed=False),
            _minimal_case("new", score=1.0, passed=True),
        ],
    )
    diff = compare_runs(baseline, candidate)
    statuses = {item.case_id: item.status for item in diff.case_diffs}
    assert statuses["better"] == "improved"
    assert statuses["worse"] == "regressed"
    assert statuses["keep"] == "unchanged"
    assert statuses["new"] == "added"
    assert statuses["gone"] == "removed"
    assert diff.improved_count == 1
    assert diff.regressed_count == 1
    assert diff.added_count == 1
    assert diff.removed_count == 1


def test_html_report_escapes_dynamic_fields_and_has_no_cdn() -> None:
    payload = _XSS_PAYLOAD
    record = RunRecord(
        run_id=f"run-{payload}",
        created_at="2020-01-01T00:00:00Z",
        git_sha="sha",
        app_version="0.6.0",
        target_name="tgt",
        mode="offline",
        dataset_path=str(payload),
        config_snapshot={"note": payload},
        overall_summary={
            "total_cases": 1,
            "passed_cases": 0,
            "pass_rate": 0.0,
            "avg_score": 0.0,
            "total_questions": 0,
            "total_failures": 1,
            "total_duplicate_skipped": 0,
            "total_duration_ms": 1.0,
        },
        tag_summaries=[
            TagSummary(
                tag=payload,
                case_count=1,
                passed_count=0,
                pass_rate=0.0,
                avg_score=0.0,
                total_questions=0,
                total_failures=1,
            )
        ],
        cases=[
            CaseRunRecord(
                case_id=payload,
                input_path=None,
                tags=[payload],
                status="error",
                overall_score=0.0,
                passed=False,
                metrics={"question_count": 0, "failure_count": 1, "duration_ms": 1.0},
                grades=[
                    GradeResult(
                        grader_name="execution",
                        passed=False,
                        score=0.0,
                        reason=payload,
                        details={"x": payload},
                    )
                ],
                output_summary={
                    "canonical_text_preview": payload,
                    "canonical_text_length": len(payload),
                    "sample_failures": [{"reason": payload, "excerpt": payload}],
                    "cleaning_summary": {payload: 1},
                },
                error_message=payload,
            )
        ],
    )
    html = render_html_report(record)
    assert payload not in html
    assert "&lt;script&gt;" in html
    assert "cdn.jsdelivr" not in html.casefold()
    assert "unpkg.com" not in html.casefold()
    assert 'src="http' not in html.casefold()


# --- QuizForge adapter: offline dirty docx + isolated e2e ---


def test_offline_adapter_runs_dirty_docx_without_llm(dirty_exam: Path) -> None:
    target = QuizForgePipelineTarget(mode="offline", llm_client=None)
    case = EvalCase(id="dirty", input_path=str(dirty_exam))
    result = target.run(case)
    assert result.status == "ok"
    assert result.metrics.get("llm_count") == 0
    assert int(result.metrics.get("question_count", 0)) >= 1
    assert isinstance(result.output.get("canonical_text"), str)
    assert result.output["canonical_text"].strip()


def test_e2e_adapter_uses_temp_sqlite_and_cleans_up(tmp_path: Path) -> None:
    real_db = BACKEND_DIR / "data" / "quizforge.db"
    before_mtime = real_db.stat().st_mtime_ns if real_db.is_file() else None

    sample = tmp_path / "rule_sample.txt"
    sample.write_text(
        "1. 选红色？\nA. 红\nB. 蓝\n答案：A\n",
        encoding="utf-8",
    )
    settings = Settings(
        _env_file=None,
        data_dir=tmp_path / "unused-data",
        database_url=f"sqlite:///{(tmp_path / 'unused-data' / 'quizforge.db').as_posix()}",
        extraction_rule_first=True,
    )
    target = QuizForgePipelineTarget(mode="e2e", settings=settings, llm_client=None)
    result = target.run(EvalCase(id="e2e-one", input_path=str(sample)))

    assert result.status == "ok"
    assert not list(tmp_path.glob("quizforge-eval-*"))
    if before_mtime is not None:
        assert real_db.stat().st_mtime_ns == before_mtime


# --- CLI end-to-end ---


def test_eval_harness_cli_init_manifest_run_compare(tmp_path: Path) -> None:
    dataset = tmp_path / "cli-ds"
    dataset.mkdir()
    txt = dataset / "one.txt"
    txt.write_text("1. 判断题。\nA. 对\nB. 错\n答案：对", encoding="utf-8")

    assert cli_main(["init-manifest", "--dataset", str(dataset)]) == 0
    manifest = dataset / "manifest.json"
    assert manifest.is_file()

    out_dir = tmp_path / "reports"
    run_argv = [
        "run",
        "--dataset",
        str(dataset),
        "--target",
        "quizforge-pipeline",
        "--target-module",
        "quizforge.eval_adapter",
        "--mode",
        "offline",
        "--output-dir",
        str(out_dir),
        "--no-html",
        "--concurrency",
        "1",
    ]
    assert cli_main(run_argv) == 0
    json_files = list(out_dir.glob("run-*.json"))
    assert len(json_files) == 1
    baseline = json_files[0]
    candidate = out_dir / "candidate.json"
    candidate.write_text(baseline.read_text(encoding="utf-8"), encoding="utf-8")

    html_out = tmp_path / "diff.html"
    assert (
        cli_main(
            [
                "compare",
                str(baseline),
                str(candidate),
                "--output-html",
                str(html_out),
            ]
        )
        == 0
    )
    assert html_out.is_file()


def test_python_m_eval_harness_module_invokes_cli(tmp_path: Path) -> None:
    dataset = tmp_path / "ds"
    dataset.mkdir()
    (dataset / "a.txt").write_text("1. Q?\nA. a\nB. b\n答案：A", encoding="utf-8")
    completed = subprocess.run(
        [
            sys.executable,
            "-m",
            "eval_harness",
            "init-manifest",
            "--dataset",
            str(dataset),
        ],
        cwd=BACKEND_DIR,
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr
    assert (dataset / "manifest.json").is_file()


def test_register_targets_hook() -> None:
    from eval_harness.target import TargetRegistry

    registry = TargetRegistry()
    register_targets(registry)
    assert registry.has("quizforge-pipeline")