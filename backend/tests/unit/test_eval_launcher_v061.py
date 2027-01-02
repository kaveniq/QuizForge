"""v0.6.1 independent QA: eval.bat launcher, CLI --open, compare --latest, version consistency.

All tests are deterministic, never touch the real database and never depend on git refs.
"""

from __future__ import annotations

import ast
import json
import os
import re
import subprocess
import sys
import tomllib
from pathlib import Path
from typing import Any

import pytest

import eval_harness.cli as eval_cli
import quizforge
from eval_harness.cli import main as cli_main
from quizforge.config import Settings

BACKEND_DIR = Path(__file__).resolve().parents[2]
REPO_ROOT = BACKEND_DIR.parent
EVAL_BAT = REPO_ROOT / "eval.bat"
CLI_SOURCE = BACKEND_DIR / "eval_harness" / "cli.py"
EXPECTED_VERSION = "0.6.1"
BACKEND_VERSION = "0.7.0"


# --- helpers ---


class _OpenRecorder:
    def __init__(self) -> None:
        self.calls: list[str] = []

    def __call__(self, url: str, *args: Any, **kwargs: Any) -> bool:
        self.calls.append(url)
        return True


@pytest.fixture
def opener(monkeypatch: pytest.MonkeyPatch) -> _OpenRecorder:
    recorder = _OpenRecorder()
    monkeypatch.setattr("webbrowser.open", recorder)
    return recorder


@pytest.fixture(autouse=True)
def _isolate_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    for key in (
        "EVAL_DEFAULT_DATASET_DIR",
        "EVAL_DEFAULT_OUTPUT_DIR",
        "EVAL_DEFAULT_CONCURRENCY",
        "EVAL_DEFAULT_MODE",
        "EVAL_DEFAULT_TARGET",
        "EVAL_DEFAULT_TARGET_MODULE",
    ):
        monkeypatch.delenv(key, raising=False)
    # cwd without any .env so that dotenv defaults cannot leak in
    monkeypatch.chdir(tmp_path)


def _make_dataset(root: Path) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    (root / "sample.txt").write_text("1. 题干？\nA. 甲\nB. 乙\n答案：A", encoding="utf-8")
    return root


def _run_offline(dataset: Path, out_dir: Path, *extra: str) -> int:
    return cli_main(
        [
            "run",
            "--dataset",
            str(dataset),
            "--target-module",
            "quizforge.eval_adapter",
            "--mode",
            "offline",
            "--output-dir",
            str(out_dir),
            "--concurrency",
            "1",
            *extra,
        ]
    )


def _write_two_reports(dataset: Path, out_dir: Path) -> tuple[Path, Path]:
    """Produce two valid RunRecord JSON files with deterministic mtime ordering."""
    assert _run_offline(dataset, out_dir, "--no-html") == 0
    generated = sorted(out_dir.glob("run-*.json"))
    assert len(generated) == 1
    payload = json.loads(generated[0].read_text(encoding="utf-8"))
    generated[0].unlink()

    older = out_dir / "run-20260101-older.json"
    newer = out_dir / "run-20260102-newer.json"
    for path, run_id in ((older, "run-older"), (newer, "run-newer")):
        payload["run_id"] = run_id
        path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    os.utime(older, ns=(1_700_000_000_000_000_000, 1_700_000_000_000_000_000))
    os.utime(newer, ns=(1_700_000_100_000_000_000, 1_700_000_100_000_000_000))
    return older, newer


# --- version / config consistency ---


def test_version_numbers_consistent_across_repo() -> None:
    assert quizforge.__version__ == BACKEND_VERSION
    pyproject = tomllib.loads((BACKEND_DIR / "pyproject.toml").read_text(encoding="utf-8"))
    assert pyproject["project"]["version"] == BACKEND_VERSION
    package = json.loads((REPO_ROOT / "frontend" / "package.json").read_text(encoding="utf-8"))
    assert package["version"] == EXPECTED_VERSION
    lock = json.loads((REPO_ROOT / "frontend" / "package-lock.json").read_text(encoding="utf-8"))
    assert lock["version"] == EXPECTED_VERSION
    assert lock["packages"][""]["version"] == EXPECTED_VERSION


def test_release_docs_mention_v061_and_eval_bat() -> None:
    readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    changelog = (REPO_ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    harness_doc = (REPO_ROOT / "docs" / "11-eval-harness.md").read_text(encoding="utf-8")
    for text in (readme, changelog, harness_doc):
        assert EXPECTED_VERSION in text
        assert "eval.bat" in text
    assert "EVAL_DEFAULT_DATASET_DIR" in (REPO_ROOT / "docs" / "09-operations.md").read_text(
        encoding="utf-8"
    )


def test_quizforge_eval_console_script_registered() -> None:
    pyproject = tomllib.loads((BACKEND_DIR / "pyproject.toml").read_text(encoding="utf-8"))
    assert pyproject["project"]["scripts"]["quizforge-eval"] == "eval_harness.cli:main"
    assert pyproject["project"]["requires-python"] == ">=3.11"


def test_eval_default_dataset_dir_setting_and_env_example_aligned() -> None:
    assert "eval_default_dataset_dir" in Settings.model_fields
    assert len(Settings.model_fields) == 54
    assert Settings(_env_file=None).eval_default_dataset_dir == ""  # type: ignore[call-arg]
    example = (BACKEND_DIR / ".env.example").read_text(encoding="utf-8")
    lines = [line.strip() for line in example.splitlines()]
    assert "EVAL_DEFAULT_DATASET_DIR=" in lines
    env_keys = {line.split("=", 1)[0] for line in lines if "=" in line and not line.startswith("#")}
    setting_keys = {name.upper() for name in Settings.model_fields}
    assert "EVAL_DEFAULT_DATASET_DIR" in env_keys & setting_keys


def test_run_dataset_falls_back_to_env_default(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, opener: _OpenRecorder
) -> None:
    dataset = _make_dataset(tmp_path / "env-ds")
    monkeypatch.setenv("EVAL_DEFAULT_DATASET_DIR", str(dataset))
    out_dir = tmp_path / "out"
    code = cli_main(
        [
            "run",
            "--target-module",
            "quizforge.eval_adapter",
            "--output-dir",
            str(out_dir),
            "--no-html",
        ]
    )
    assert code == 0
    assert len(list(out_dir.glob("run-*.json"))) == 1


def test_run_without_dataset_and_without_env_default_is_usage_error() -> None:
    with pytest.raises(SystemExit) as exc:
        cli_main(["run"])
    assert exc.value.code == 2


# --- CLI --open: webbrowser only, no shell ---


def test_cli_source_opens_browser_via_webbrowser_without_shell() -> None:
    tree = ast.parse(CLI_SOURCE.read_text(encoding="utf-8"))
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module.split(".")[0])
    assert "webbrowser" in imported
    assert not imported & {"subprocess", "shlex", "pty"}
    called: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name):
                called.add(f"{func.value.id}.{func.attr}")
    assert "webbrowser.open" in called
    assert not called & {"os.system", "os.popen", "os.startfile"}


def test_run_open_invokes_webbrowser_with_local_html_uri(
    tmp_path: Path, opener: _OpenRecorder
) -> None:
    dataset = _make_dataset(tmp_path / "测评 集")
    out_dir = tmp_path / "输出 目录"
    assert _run_offline(dataset, out_dir, "--open") == 0
    html_files = list(out_dir.glob("run-*.html"))
    assert len(html_files) == 1
    assert opener.calls == [html_files[0].resolve().as_uri()]
    assert opener.calls[0].startswith("file:///")


def test_run_without_open_does_not_launch_browser(tmp_path: Path, opener: _OpenRecorder) -> None:
    dataset = _make_dataset(tmp_path / "ds")
    assert _run_offline(dataset, tmp_path / "out") == 0
    assert opener.calls == []


def test_run_open_with_no_html_skips_browser_with_hint(
    tmp_path: Path, opener: _OpenRecorder, capsys: pytest.CaptureFixture[str]
) -> None:
    dataset = _make_dataset(tmp_path / "ds")
    assert _run_offline(dataset, tmp_path / "out", "--no-html", "--open") == 0
    assert opener.calls == []
    assert "--no-html" in capsys.readouterr().err


# --- compare --latest ---


def test_compare_latest_picks_two_newest_reports_and_opens_diff(
    tmp_path: Path, opener: _OpenRecorder, capsys: pytest.CaptureFixture[str]
) -> None:
    out_dir = tmp_path / "reports"
    older, newer = _write_two_reports(_make_dataset(tmp_path / "ds"), out_dir)
    # noise that must be ignored
    (out_dir / "manifest.json").write_text("{}", encoding="utf-8")
    (out_dir / "x.expected.json").write_text("{}", encoding="utf-8")
    (out_dir / "garbage.json").write_text("not json", encoding="utf-8")
    (out_dir / "list.json").write_text("[]", encoding="utf-8")

    code = cli_main(["compare", "--latest", "--output-dir", str(out_dir), "--open"])
    assert code == 0
    stdout = capsys.readouterr().out
    assert str(older.resolve()) in stdout
    assert str(newer.resolve()) in stdout
    diff_html = out_dir / "diff-run-older-vs-run-newer.html"
    assert diff_html.is_file()
    assert opener.calls == [diff_html.resolve().as_uri()]


def test_compare_latest_without_open_writes_html_but_no_browser(
    tmp_path: Path, opener: _OpenRecorder
) -> None:
    out_dir = tmp_path / "reports"
    _write_two_reports(_make_dataset(tmp_path / "ds"), out_dir)
    assert cli_main(["compare", "--latest", "--output-dir", str(out_dir)]) == 0
    assert (out_dir / "diff-run-older-vs-run-newer.html").is_file()
    assert opener.calls == []


def test_compare_latest_with_single_report_fails_friendly(
    tmp_path: Path, opener: _OpenRecorder, capsys: pytest.CaptureFixture[str]
) -> None:
    out_dir = tmp_path / "reports"
    older, _ = _write_two_reports(_make_dataset(tmp_path / "ds"), out_dir)
    (out_dir / "run-20260102-newer.json").unlink()
    assert older.is_file()
    code = cli_main(["compare", "--latest", "--output-dir", str(out_dir), "--open"])
    captured = capsys.readouterr()
    assert code != 0
    assert "不足两份" in captured.err
    assert "Traceback" not in captured.err
    assert opener.calls == []


@pytest.mark.parametrize("scenario", ["missing_dir", "empty_dir", "only_invalid"])
def test_compare_latest_with_no_valid_reports_fails_friendly(
    tmp_path: Path,
    opener: _OpenRecorder,
    capsys: pytest.CaptureFixture[str],
    scenario: str,
) -> None:
    out_dir = tmp_path / "reports"
    if scenario != "missing_dir":
        out_dir.mkdir()
    if scenario == "only_invalid":
        (out_dir / "manifest.json").write_text("{}", encoding="utf-8")
        (out_dir / "bad.json").write_text("{", encoding="utf-8")
    code = cli_main(["compare", "--latest", "--output-dir", str(out_dir)])
    captured = capsys.readouterr()
    assert code != 0
    assert "不足两份" in captured.err
    assert opener.calls == []


def test_compare_latest_rejects_manual_paths_and_plain_compare_requires_both(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli_main(["compare", "--latest", "a.json", "--output-dir", str(tmp_path)]) != 0
    assert "--latest" in capsys.readouterr().err
    assert cli_main(["compare"]) != 0
    assert "--latest" in capsys.readouterr().err
    assert cli_main(["compare", "only-one.json"]) != 0


def test_compare_explicit_paths_still_work_and_open(tmp_path: Path, opener: _OpenRecorder) -> None:
    out_dir = tmp_path / "reports"
    older, newer = _write_two_reports(_make_dataset(tmp_path / "ds"), out_dir)
    html_out = tmp_path / "diff 输出" / "d.html"
    code = cli_main(["compare", str(older), str(newer), "--output-html", str(html_out), "--open"])
    assert code == 0
    assert opener.calls == [html_out.resolve().as_uri()]


def test_compare_latest_report_filename_is_sanitized(tmp_path: Path) -> None:
    assert eval_cli._sanitize_filename_part('a<b>:"c/d\\e|f?g*') == "a_b_c_d_e_f_g_"
    assert eval_cli._sanitize_filename_part("   ") == "report"


# --- eval.bat static checks (platform independent) ---


@pytest.fixture(scope="module")
def bat_text() -> str:
    raw = EVAL_BAT.read_bytes()
    assert not raw.startswith(b"\xef\xbb\xbf"), "BOM before @echo off breaks cmd parsing"
    assert b"\r\n" in raw
    assert b"\n" not in raw.replace(b"\r\n", b""), "bare LF line endings break cmd labels"
    return raw.decode("utf-8")


def test_eval_bat_header_and_version(bat_text: str) -> None:
    lines = bat_text.splitlines()
    assert lines[0].strip().lower() == "@echo off"
    assert "chcp 65001" in bat_text
    assert "setlocal EnableExtensions DisableDelayedExpansion" in bat_text
    assert f"v{EXPECTED_VERSION}" in bat_text
    assert "0.6.0" not in bat_text


def test_eval_bat_all_pause_gated_by_eval_no_pause(bat_text: str) -> None:
    pause_lines = [
        line.strip() for line in bat_text.splitlines() if re.search(r"(?i)\bpause\b", line)
    ]
    assert pause_lines, "launcher should pause for double-click users"
    for line in pause_lines:
        assert line.startswith('if /I not "%EVAL_NO_PAUSE%"=="1" pause'), line
    assert 'if /I "%EVAL_NO_OPEN%"=="1" set "OPEN_FLAG="' in bat_text


def test_eval_bat_goto_targets_all_defined(bat_text: str) -> None:
    labels = {m.group(1).lower() for m in re.finditer(r"(?m)^:(\w+)", bat_text)}
    targets = {
        m.group(1).lower()
        for m in re.finditer(r"(?i)\b(?:goto|call)\s+:(\w+)", bat_text)
        if m.group(1).lower() != "eof"
    }
    assert targets - labels == set()


def test_eval_bat_paths_are_quoted_and_no_unsafe_patterns(bat_text: str) -> None:
    for line in bat_text.splitlines():
        stripped = line.strip()
        if stripped.lower().startswith(("rem", "::", "echo")):
            continue
        # every python invocation must quote interpreter and paths
        if "-m eval_harness" in stripped:
            assert stripped.startswith('"%PYTHON_EXE%" -m eval_harness'), stripped
            for var in ("%DATASET_DIR%",):
                for match in re.finditer(re.escape(var), stripped):
                    before = stripped[: match.start()]
                    assert before.count('"') % 2 == 1, f"unquoted {var}: {stripped}"
        assert not re.search(r"%[1-9]\b", stripped), f"raw positional arg: {stripped}"
    assert 'set "DATASET_DIR=%~f1"' in bat_text
    assert 'pushd "%BACKEND_DIR%"' in bat_text
    assert "popd" in bat_text
    # no eval-style or delayed-expansion execution of user input
    assert not re.search(r"(?i)\bcmd\s+/c\b", bat_text)
    assert not re.search(r"(?im)^\s*start\b", bat_text)
    assert not re.search(r"(?i)\bpowershell\b", bat_text)


def test_eval_bat_never_references_real_database(bat_text: str) -> None:
    lowered = bat_text.lower()
    assert "quizforge.db" not in lowered
    assert "d:\\quizforge" not in lowered
    assert "data\\" not in lowered


# --- eval.bat execution (Windows only, non-interactive, never blocks on pause) ---


windows_only = pytest.mark.skipif(sys.platform != "win32", reason="eval.bat requires cmd.exe")


def _run_bat(*args: str, extra_env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, "EVAL_NO_PAUSE": "1", "EVAL_NO_OPEN": "1"}
    env.pop("EVAL_DEFAULT_DATASET_DIR", None)
    if extra_env:
        env.update(extra_env)
    return subprocess.run(
        [str(EVAL_BAT), *args],
        cwd=REPO_ROOT,
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
        check=False,
    )


@windows_only
@pytest.mark.parametrize("flag", ["-h", "--help", "/?"])
def test_eval_bat_help_exits_zero_without_blocking(flag: str) -> None:
    result = _run_bat(flag)
    assert result.returncode == 0, result.stderr
    assert EXPECTED_VERSION in result.stdout


@windows_only
def test_eval_bat_missing_dataset_fails_nonzero_without_blocking(tmp_path: Path) -> None:
    result = _run_bat(str(tmp_path / "不存在 的 目录"))
    assert result.returncode == 1
    assert "找不到测评集路径" in result.stdout


@windows_only
def test_eval_bat_unsupported_action_fails_nonzero(tmp_path: Path) -> None:
    dataset = _make_dataset(tmp_path / "测评集 one")
    result = _run_bat(str(dataset), "bogus & calc")
    assert result.returncode == 1
    assert "不支持的快捷参数" in result.stdout


@windows_only
def test_eval_bat_init_with_chinese_and_space_path(tmp_path: Path) -> None:
    dataset = _make_dataset(tmp_path / "我的 测评集 (1)")
    result = _run_bat(str(dataset), "init")
    assert result.returncode == 0, result.stdout + result.stderr
    assert (dataset / "manifest.json").is_file()
    assert "测评流程执行成功" in result.stdout


@windows_only
def test_eval_bat_compare_with_chinese_space_path(tmp_path: Path) -> None:
    out_dir = tmp_path / "报告 目录 x"
    _write_two_reports(_make_dataset(tmp_path / "ds"), out_dir)
    result = _run_bat(str(out_dir), "compare")
    assert result.returncode == 0, result.stdout + result.stderr
    assert (out_dir / "diff-run-older-vs-run-newer.html").is_file()


@windows_only
def test_eval_bat_compare_with_too_few_reports_fails_friendly(tmp_path: Path) -> None:
    out_dir = tmp_path / "空 报告 目录"
    out_dir.mkdir()
    (out_dir / "run-20260101-only.json").write_text(
        json.dumps({"run_id": "r", "cases": []}), encoding="utf-8"
    )
    result = _run_bat(str(out_dir), "compare")
    assert result.returncode != 0
    assert "不足两份" in result.stdout + result.stderr
    assert "Traceback" not in result.stdout + result.stderr
