"""Command-line interface for the generic Eval Harness (zero business static imports)."""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import webbrowser
from collections.abc import Sequence
from pathlib import Path

from eval_harness.dataset import generate_manifest, load_dataset
from eval_harness.reporter import compare_runs, format_terminal_summary, render_html_report
from eval_harness.runner import EvalRunner, save_run_record
from eval_harness.schema import RunRecord
from eval_harness.target import TargetRegistry

_UNSAFE_FILENAME_RE = re.compile(r'[<>:"/\\|?*]+')


def _read_dotenv_defaults(env_file: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not env_file.is_file():
        return values
    try:
        for raw_line in env_file.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, val = line.split("=", 1)
            key = key.strip()
            val = val.strip().strip('"').strip("'")
            if key:
                values[key] = val
    except OSError:
        return values
    return values


def _load_dotenv_cache() -> dict[str, str]:
    cwd_env = Path.cwd() / ".env"
    if cwd_env.is_file():
        return _read_dotenv_defaults(cwd_env)
    backend_env = Path.cwd() / "backend" / ".env"
    if backend_env.is_file():
        return _read_dotenv_defaults(backend_env)
    return {}


def _get_default_env(key: str, fallback: str, dotenv_cache: dict[str, str]) -> str:
    env_val = os.environ.get(key)
    if env_val is not None and env_val.strip():
        return env_val.strip()
    file_val = dotenv_cache.get(key)
    if file_val is not None and file_val.strip():
        return file_val.strip()
    return fallback


def _get_default_int(key: str, fallback: int, dotenv_cache: dict[str, str]) -> int:
    raw = _get_default_env(key, str(fallback), dotenv_cache)
    try:
        parsed = int(raw)
        return parsed if parsed >= 1 else fallback
    except ValueError:
        return fallback


def _sanitize_filename_part(value: str) -> str:
    cleaned = _UNSAFE_FILENAME_RE.sub("_", value.strip())
    return cleaned or "report"


def _open_html_report(html_path: Path) -> None:
    webbrowser.open(html_path.resolve().as_uri())


def _find_latest_run_files(output_dir: Path) -> list[Path]:
    """Scan output_dir for valid RunRecord JSON files sorted oldest -> newest."""
    if not output_dir.is_dir():
        return []

    candidates: list[tuple[int, str, str, Path]] = []
    for path in output_dir.glob("*.json"):
        if not path.is_file():
            continue
        lower_name = path.name.lower()
        if lower_name == "manifest.json" or lower_name.endswith(".expected.json"):
            continue
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError, UnicodeDecodeError):
            continue
        if not isinstance(payload, dict):
            continue
        run_id = payload.get("run_id")
        cases = payload.get("cases")
        if not isinstance(run_id, str) or not run_id.strip() or not isinstance(cases, list):
            continue
        created_at = payload.get("created_at")
        created_str = created_at if isinstance(created_at, str) else ""
        try:
            mtime_ns = path.stat().st_mtime_ns
        except OSError:
            mtime_ns = 0
        candidates.append((mtime_ns, created_str, path.name, path))

    candidates.sort(key=lambda item: (item[0], item[1], item[2]))
    return [item[3] for item in candidates]


def _build_parser(dotenv_cache: dict[str, str]) -> argparse.ArgumentParser:
    default_dataset_dir = _get_default_env("EVAL_DEFAULT_DATASET_DIR", "", dotenv_cache)
    default_output_dir = _get_default_env("EVAL_DEFAULT_OUTPUT_DIR", "eval_reports", dotenv_cache)
    default_concurrency = _get_default_int("EVAL_DEFAULT_CONCURRENCY", 1, dotenv_cache)
    default_mode = _get_default_env("EVAL_DEFAULT_MODE", "offline", dotenv_cache)
    default_target_module = _get_default_env(
        "EVAL_DEFAULT_TARGET_MODULE", "quizforge.eval_adapter", dotenv_cache
    )
    default_target = _get_default_env("EVAL_DEFAULT_TARGET", "quizforge-pipeline", dotenv_cache)

    parser = argparse.ArgumentParser(
        prog="eval_harness",
        description="通用轻量级测评中台雏形 CLI（零业务侵入）",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    run_parser = subparsers.add_parser("run", help="执行批量测评并生成 JSON / HTML 报告")
    run_parser.add_argument(
        "--dataset",
        required=not bool(default_dataset_dir),
        default=default_dataset_dir,
        help="测评集路径（目录、manifest.json 或单文件；未传时读取 EVAL_DEFAULT_DATASET_DIR）",
    )
    run_parser.add_argument("--target", default=default_target, help="被测 Target 注册名")
    run_parser.add_argument(
        "--target-module",
        default=default_target_module,
        help="动态加载的适配器模块路径（逗号分隔支持多个，留空不自动加载）",
    )
    run_parser.add_argument(
        "--mode",
        choices=("offline", "e2e"),
        default=default_mode if default_mode in ("offline", "e2e") else "offline",
        help="运行模式（offline 或 e2e）",
    )
    run_parser.add_argument("--output-dir", default=default_output_dir, help="报告输出目录")
    run_parser.add_argument("--tags", default="", help="按标签过滤（逗号分隔，匹配任意标签）")
    run_parser.add_argument(
        "--concurrency", type=int, default=default_concurrency, help="并发度（>=1）"
    )
    run_parser.add_argument("--compare", default="", help="可选基线 RunRecord JSON 路径")
    run_parser.add_argument(
        "--html",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="是否生成自包含单文件 HTML 报告（默认开启）",
    )
    run_parser.add_argument(
        "--open",
        action="store_true",
        default=False,
        help="生成 HTML 报告后自动使用默认浏览器打开",
    )

    compare_parser = subparsers.add_parser("compare", help="对比两份历史 RunRecord JSON")
    compare_parser.add_argument(
        "baseline", nargs="?", default=None, help="基线 RunRecord JSON 文件路径"
    )
    compare_parser.add_argument(
        "candidate", nargs="?", default=None, help="候选 RunRecord JSON 文件路径"
    )
    compare_parser.add_argument(
        "--latest",
        action="store_true",
        default=False,
        help="自动扫描输出目录内最近两份测评报告 JSON 进行回归对比",
    )
    compare_parser.add_argument(
        "--output-dir",
        default=default_output_dir,
        help="报告输出目录（供 --latest 扫描与默认 Diff HTML 输出）",
    )
    compare_parser.add_argument("--output-html", default="", help="可选输出 Diff HTML 报告路径")
    compare_parser.add_argument(
        "--open",
        action="store_true",
        default=False,
        help="生成 Diff HTML 报告后自动使用默认浏览器打开",
    )

    init_parser = subparsers.add_parser("init-manifest", help="扫描目录生成标准 manifest.json 模板")
    init_parser.add_argument("--dataset", required=True, help="待扫描的测评集目录")
    init_parser.add_argument("--output", default="", help="输出 manifest.json 路径（默认写入数据集目录）")

    return parser


def _cmd_run(args: argparse.Namespace) -> int:
    registry = TargetRegistry()
    raw_modules = str(args.target_module or "").strip()
    if raw_modules:
        for mod_name in (item.strip() for item in raw_modules.split(",") if item.strip()):
            registry.load_module(mod_name)

    target = registry.create(args.target, mode=args.mode)
    tag_list = [t.strip() for t in str(args.tags or "").split(",") if t.strip()]
    cases = load_dataset(Path(args.dataset), tags=tag_list or None)
    if not cases:
        sys.stderr.write("未加载到任何测评样本，请检查 --dataset 路径或 --tags 过滤条件。\n")
        return 1

    runner = EvalRunner(
        target=target,
        concurrency=args.concurrency,
        mode=args.mode,
        dataset_path=str(Path(args.dataset)),
    )
    output_dir = Path(args.output_dir)
    record = runner.run(cases)
    json_path = save_run_record(record, output_dir)

    diff = None
    if args.compare:
        baseline = RunRecord.load(Path(args.compare))
        diff = compare_runs(baseline, record)

    summary = format_terminal_summary(record, diff=diff)
    sys.stdout.write(summary + "\n")
    sys.stdout.write(f"JSON 报告: {json_path.resolve()}\n")

    if args.html:
        html_path = output_dir / f"{record.run_id}.html"
        html_path.write_text(render_html_report(record, diff=diff), encoding="utf-8")
        sys.stdout.write(f"HTML 报告: {html_path.resolve()}\n")
        if args.open:
            _open_html_report(html_path)
    elif args.open:
        sys.stderr.write("提示: 已通过 --no-html 禁用 HTML 生成，跳过自动打开浏览器。\n")

    return 0


def _cmd_compare(args: argparse.Namespace) -> int:
    output_dir = Path(args.output_dir)
    if args.latest:
        if args.baseline or args.candidate:
            sys.stderr.write("错误: 使用 --latest 时不能同时传入手动报告路径参数。\n")
            return 1
        run_files = _find_latest_run_files(output_dir)
        if len(run_files) < 2:
            sys.stderr.write(
                f"输出目录 '{output_dir}' 中不足两份测评报告 JSON（当前找到 {len(run_files)} 份），"
                "无法自动对比。请先至少运行两次测评后再执行 compare --latest。\n"
            )
            return 1
        baseline_path = run_files[-2]
        candidate_path = run_files[-1]
    else:
        if not args.baseline or not args.candidate:
            sys.stderr.write(
                "错误: 请提供基线与候选两份 JSON 报告路径，或使用 --latest 自动对比最近两份报告。\n"
            )
            return 1
        baseline_path = Path(args.baseline)
        candidate_path = Path(args.candidate)

    baseline = RunRecord.load(baseline_path)
    candidate = RunRecord.load(candidate_path)
    diff = compare_runs(baseline, candidate)
    summary = format_terminal_summary(candidate, diff=diff)
    sys.stdout.write(summary + "\n")
    sys.stdout.write(f"基线报告: {baseline_path.resolve()}\n")
    sys.stdout.write(f"候选报告: {candidate_path.resolve()}\n")

    html_path: Path | None = None
    if args.output_html:
        html_path = Path(args.output_html)
    elif args.latest or args.open:
        base_part = _sanitize_filename_part(baseline.run_id)
        cand_part = _sanitize_filename_part(candidate.run_id)
        html_path = output_dir / f"diff-{base_part}-vs-{cand_part}.html"

    if html_path is not None:
        html_path.parent.mkdir(parents=True, exist_ok=True)
        html_path.write_text(render_html_report(candidate, diff=diff), encoding="utf-8")
        sys.stdout.write(f"Diff HTML 报告: {html_path.resolve()}\n")
        if args.open:
            _open_html_report(html_path)

    return 0


def _cmd_init_manifest(args: argparse.Namespace) -> int:
    dataset_dir = Path(args.dataset)
    output_path = Path(args.output) if args.output else dataset_dir / "manifest.json"
    manifest = generate_manifest(dataset_dir, output_path=output_path)
    sys.stdout.write(
        f"已生成 manifest: {output_path.resolve()}（共 {len(manifest['cases'])} 条样本）\n"
    )
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    dotenv_cache = _load_dotenv_cache()
    parser = _build_parser(dotenv_cache)
    args = parser.parse_args(list(argv) if argv is not None else None)
    try:
        if args.command == "run":
            return _cmd_run(args)
        if args.command == "compare":
            return _cmd_compare(args)
        if args.command == "init-manifest":
            return _cmd_init_manifest(args)
    except Exception as exc:
        sys.stderr.write(f"错误: {exc}\n")
        return 1
    return 1
