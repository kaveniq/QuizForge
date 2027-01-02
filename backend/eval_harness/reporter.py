"""Baseline diffing, terminal reporting, and self-contained single-file HTML dashboards."""

from __future__ import annotations

import html
import json
from typing import Any

from eval_harness.schema import CaseDiff, CaseRunRecord, DiffReport, RunRecord, TagDiff


def _metric_int(record: CaseRunRecord, key: str) -> int:
    val = record.metrics.get(key, 0)
    return int(val) if isinstance(val, (int, float)) else 0


def _metric_float(record: CaseRunRecord, key: str) -> float:
    val = record.metrics.get(key, 0.0)
    return float(val) if isinstance(val, (int, float)) else 0.0


def compare_runs(
    baseline: RunRecord,
    candidate: RunRecord,
    *,
    score_epsilon: float = 1e-4,
) -> DiffReport:
    """Compare two immutable RunRecords and classify per-case & per-tag changes."""
    base_map = {case.case_id: case for case in baseline.cases}
    cand_map = {case.case_id: case for case in candidate.cases}

    ordered_ids: list[str] = [case.case_id for case in baseline.cases]
    for case in candidate.cases:
        if case.case_id not in base_map:
            ordered_ids.append(case.case_id)

    case_diffs: list[CaseDiff] = []
    improved = 0
    regressed = 0
    unchanged = 0
    added = 0
    removed = 0

    for case_id in ordered_ids:
        base = base_map.get(case_id)
        cand = cand_map.get(case_id)
        if base is None and cand is not None:
            added += 1
            case_diffs.append(
                CaseDiff(
                    case_id=case_id,
                    status="added",
                    tags=list(cand.tags),
                    candidate_score=cand.overall_score,
                    candidate_passed=cand.passed,
                    candidate_questions=_metric_int(cand, "question_count"),
                    candidate_failures=_metric_int(cand, "failure_count"),
                    candidate_duration_ms=_metric_float(cand, "duration_ms"),
                )
            )
            continue
        if base is not None and cand is None:
            removed += 1
            case_diffs.append(
                CaseDiff(
                    case_id=case_id,
                    status="removed",
                    tags=list(base.tags),
                    baseline_score=base.overall_score,
                    baseline_passed=base.passed,
                    baseline_questions=_metric_int(base, "question_count"),
                    baseline_failures=_metric_int(base, "failure_count"),
                    baseline_duration_ms=_metric_float(base, "duration_ms"),
                )
            )
            continue

        assert base is not None and cand is not None
        score_delta = round(cand.overall_score - base.overall_score, 4)
        base_q = _metric_int(base, "question_count")
        cand_q = _metric_int(cand, "question_count")
        base_f = _metric_int(base, "failure_count")
        cand_f = _metric_int(cand, "failure_count")
        base_d = _metric_float(base, "duration_ms")
        cand_d = _metric_float(cand, "duration_ms")

        if (base.passed and not cand.passed) or score_delta < -score_epsilon:
            status = "regressed"
            regressed += 1
        elif (not base.passed and cand.passed) or score_delta > score_epsilon:
            status = "improved"
            improved += 1
        else:
            status = "unchanged"
            unchanged += 1

        case_diffs.append(
            CaseDiff(
                case_id=case_id,
                status=status,
                tags=list(cand.tags or base.tags),
                baseline_score=base.overall_score,
                candidate_score=cand.overall_score,
                score_delta=score_delta,
                baseline_passed=base.passed,
                candidate_passed=cand.passed,
                baseline_questions=base_q,
                candidate_questions=cand_q,
                question_delta=cand_q - base_q,
                baseline_failures=base_f,
                candidate_failures=cand_f,
                failure_delta=cand_f - base_f,
                baseline_duration_ms=base_d,
                candidate_duration_ms=cand_d,
                duration_delta_ms=round(cand_d - base_d, 2),
            )
        )

    base_tags = {item.tag: item for item in baseline.tag_summaries}
    cand_tags = {item.tag: item for item in candidate.tag_summaries}
    tag_diffs: list[TagDiff] = []
    for tag in sorted(set(base_tags) | set(cand_tags)):
        bt = base_tags.get(tag)
        ct = cand_tags.get(tag)
        b_score = bt.avg_score if bt is not None else None
        c_score = ct.avg_score if ct is not None else None
        b_pass = bt.pass_rate if bt is not None else None
        c_pass = ct.pass_rate if ct is not None else None
        tag_diffs.append(
            TagDiff(
                tag=tag,
                baseline_avg_score=b_score,
                candidate_avg_score=c_score,
                score_delta=(
                    round(c_score - b_score, 4)
                    if b_score is not None and c_score is not None
                    else None
                ),
                baseline_pass_rate=b_pass,
                candidate_pass_rate=c_pass,
                pass_rate_delta=(
                    round(c_pass - b_pass, 4)
                    if b_pass is not None and c_pass is not None
                    else None
                ),
            )
        )

    base_avg = float(baseline.overall_summary.get("avg_score", 0.0))
    cand_avg = float(candidate.overall_summary.get("avg_score", 0.0))
    base_pr = float(baseline.overall_summary.get("pass_rate", 0.0))
    cand_pr = float(candidate.overall_summary.get("pass_rate", 0.0))

    return DiffReport(
        baseline_run_id=baseline.run_id,
        candidate_run_id=candidate.run_id,
        baseline_git_sha=baseline.git_sha,
        candidate_git_sha=candidate.git_sha,
        improved_count=improved,
        regressed_count=regressed,
        unchanged_count=unchanged,
        added_count=added,
        removed_count=removed,
        overall_score_delta=round(cand_avg - base_avg, 4),
        overall_pass_rate_delta=round(cand_pr - base_pr, 4),
        tag_diffs=tag_diffs,
        case_diffs=case_diffs,
    )


def _fmt_signed(value: float | None, *, percent: bool = False) -> str:
    if value is None:
        return "N/A"
    if percent:
        return f"{value * 100:+.1f}%"
    return f"{value:+.4f}"


def format_terminal_summary(record: RunRecord, diff: DiffReport | None = None) -> str:
    """Format a concise, readable terminal report for a RunRecord and optional DiffReport."""
    s = record.overall_summary
    lines: list[str] = [
        "=" * 72,
        f"Eval Harness Report | run_id={record.run_id}",
        f"Target: {record.target_name} | Mode: {record.mode} | Version: {record.app_version} | Git: {record.git_sha}",
        f"Dataset: {record.dataset_path}",
        "-" * 72,
        (
            f"Cases: {s.get('passed_cases', 0)}/{s.get('total_cases', 0)} passed "
            f"({float(s.get('pass_rate', 0.0)) * 100:.1f}%) | "
            f"Avg Score: {float(s.get('avg_score', 0.0)):.4f}"
        ),
        (
            f"Questions: {s.get('total_questions', 0)} "
            f"(rule={s.get('total_rule_questions', 0)}, llm={s.get('total_llm_questions', 0)}) | "
            f"Failures: {s.get('total_failures', 0)} | "
            f"Dedup Skipped: {s.get('total_duplicate_skipped', 0)} | "
            f"Duration: {float(s.get('total_duration_ms', 0.0)):.1f} ms"
        ),
    ]

    if record.tag_summaries:
        lines.append("-" * 72)
        lines.append("Tag Breakdown:")
        for tag_sum in record.tag_summaries:
            lines.append(
                f"  [{tag_sum.tag}] {tag_sum.passed_count}/{tag_sum.case_count} "
                f"({tag_sum.pass_rate * 100:.1f}%) | avg={tag_sum.avg_score:.4f} | "
                f"Q={tag_sum.total_questions} F={tag_sum.total_failures}"
            )

    if diff is not None:
        lines.append("-" * 72)
        lines.append(
            f"Baseline Diff ({diff.baseline_run_id} [{diff.baseline_git_sha}] -> "
            f"{diff.candidate_run_id} [{diff.candidate_git_sha}]):"
        )
        lines.append(
            f"  Improved: {diff.improved_count} | Regressed: {diff.regressed_count} | "
            f"Unchanged: {diff.unchanged_count} | Added: {diff.added_count} | Removed: {diff.removed_count}"
        )
        lines.append(
            f"  Avg Score Delta: {_fmt_signed(diff.overall_score_delta)} | "
            f"Pass Rate Delta: {_fmt_signed(diff.overall_pass_rate_delta, percent=True)}"
        )
        regressed_items = [item for item in diff.case_diffs if item.status == "regressed"]
        if regressed_items:
            lines.append("  Regressed Cases:")
            for item in regressed_items:
                lines.append(
                    f"    - {item.case_id}: {item.baseline_score} -> {item.candidate_score} "
                    f"({_fmt_signed(item.score_delta)})"
                )
        improved_items = [item for item in diff.case_diffs if item.status == "improved"]
        if improved_items:
            lines.append("  Improved Cases:")
            for item in improved_items:
                lines.append(
                    f"    + {item.case_id}: {item.baseline_score} -> {item.candidate_score} "
                    f"({_fmt_signed(item.score_delta)})"
                )

    lines.append("-" * 72)
    lines.append("Cases:")
    for case in record.cases:
        badge = "PASS" if case.passed else ("ERR " if case.status != "ok" else "FAIL")
        q_cnt = _metric_int(case, "question_count")
        f_cnt = _metric_int(case, "failure_count")
        dur = _metric_float(case, "duration_ms")
        tag_str = f" [{','.join(case.tags)}]" if case.tags else ""
        lines.append(
            f"  [{badge}] {case.case_id}{tag_str} | score={case.overall_score:.4f} | "
            f"Q={q_cnt} F={f_cnt} | {dur:.1f}ms"
        )
        if not case.passed:
            failed_reasons = [
                f"{g.grader_name}: {g.reason}" for g in case.grades if not g.passed
            ]
            if failed_reasons:
                lines.append("         " + " | ".join(failed_reasons))
    lines.append("=" * 72)
    return "\n".join(lines)


def _esc(value: Any) -> str:
    return html.escape(str(value), quote=True)


def _render_diff_section(diff: DiffReport) -> str:
    regressed_rows = []
    for item in diff.case_diffs:
        if item.status not in ("regressed", "improved", "added", "removed"):
            continue
        row_cls = f"diff-{item.status}"
        b_score = f"{item.baseline_score:.4f}" if item.baseline_score is not None else "-"
        c_score = f"{item.candidate_score:.4f}" if item.candidate_score is not None else "-"
        delta_str = _fmt_signed(item.score_delta)
        q_delta = f"{item.question_delta:+d}" if item.question_delta is not None else "-"
        f_delta = f"{item.failure_delta:+d}" if item.failure_delta is not None else "-"
        regressed_rows.append(
            f"<tr class='{row_cls}'>"
            f"<td><code>{_esc(item.case_id)}</code></td>"
            f"<td><span class='badge badge-{_esc(item.status)}'>{_esc(item.status.upper())}</span></td>"
            f"<td>{_esc(', '.join(item.tags) or 'untagged')}</td>"
            f"<td>{b_score}</td>"
            f"<td>{c_score}</td>"
            f"<td><strong>{_esc(delta_str)}</strong></td>"
            f"<td>{_esc(q_delta)}</td>"
            f"<td>{_esc(f_delta)}</td>"
            f"</tr>"
        )

    tag_diff_rows = []
    for td in diff.tag_diffs:
        b_s = f"{td.baseline_avg_score:.4f}" if td.baseline_avg_score is not None else "-"
        c_s = f"{td.candidate_avg_score:.4f}" if td.candidate_avg_score is not None else "-"
        tag_diff_rows.append(
            "<tr>"
            f"<td>{_esc(td.tag)}</td>"
            f"<td>{b_s}</td>"
            f"<td>{c_s}</td>"
            f"<td>{_esc(_fmt_signed(td.score_delta))}</td>"
            f"<td>{_esc(_fmt_signed(td.pass_rate_delta, percent=True))}</td>"
            "</tr>"
        )

    diff_table_html = (
        "<table><thead><tr>"
        "<th>样本 ID</th><th>状态</th><th>标签</th><th>基线分</th><th>当前分</th>"
        "<th>分差</th><th>题数变化</th><th>失败数变化</th>"
        "</tr></thead><tbody>"
        + "".join(regressed_rows)
        + "</tbody></table>"
        if regressed_rows
        else "<p class='muted'>所有样本得分与通过状态均与基线持平。</p>"
    )

    tag_diff_html = (
        "<h3>按标签对比变化</h3>"
        "<table><thead><tr><th>标签</th><th>基线均分</th><th>当前均分</th><th>均分变化</th><th>通过率变化</th></tr></thead>"
        "<tbody>" + "".join(tag_diff_rows) + "</tbody></table>"
        if tag_diff_rows
        else ""
    )

    reg_highlight = " kpi-danger" if diff.regressed_count > 0 else ""
    imp_highlight = " kpi-success" if diff.improved_count > 0 else ""
    return (
        "<section class='card'>"
        f"<h2>基线回归对比（{_esc(diff.baseline_run_id)} [{_esc(diff.baseline_git_sha)}] "
        f"&rarr; {_esc(diff.candidate_run_id)} [{_esc(diff.candidate_git_sha)}]）</h2>"
        "<div class='kpi-grid'>"
        f"<div class='kpi{imp_highlight}'><div class='kpi-label'>提升 (Improved)</div><div class='kpi-value'>{diff.improved_count}</div></div>"
        f"<div class='kpi{reg_highlight}'><div class='kpi-label'>退化 (Regressed)</div><div class='kpi-value'>{diff.regressed_count}</div></div>"
        f"<div class='kpi'><div class='kpi-label'>持平 (Unchanged)</div><div class='kpi-value'>{diff.unchanged_count}</div></div>"
        f"<div class='kpi'><div class='kpi-label'>新增 / 移除</div><div class='kpi-value'>+{diff.added_count} / -{diff.removed_count}</div></div>"
        f"<div class='kpi'><div class='kpi-label'>均分变化</div><div class='kpi-value'>{_esc(_fmt_signed(diff.overall_score_delta))}</div></div>"
        f"<div class='kpi'><div class='kpi-label'>通过率变化</div><div class='kpi-value'>{_esc(_fmt_signed(diff.overall_pass_rate_delta, percent=True))}</div></div>"
        "</div>"
        f"{diff_table_html}"
        f"{tag_diff_html}"
        "</section>"
    )


def _render_case_detail(case: CaseRunRecord) -> str:
    status_cls = "pass" if case.passed else ("err" if case.status != "ok" else "fail")
    status_label = "PASS" if case.passed else ("ERROR" if case.status != "ok" else "FAIL")
    q_cnt = _metric_int(case, "question_count")
    f_cnt = _metric_int(case, "failure_count")
    dur = _metric_float(case, "duration_ms")
    tags_html = "".join(f"<span class='tag'>{_esc(t)}</span>" for t in case.tags)

    grade_rows = []
    for g in case.grades:
        g_cls = "pass" if g.passed else "fail"
        g_label = "PASS" if g.passed else "FAIL"
        details_json = json.dumps(g.details, ensure_ascii=False) if g.details else ""
        grade_rows.append(
            "<tr>"
            f"<td><code>{_esc(g.grader_name)}</code></td>"
            f"<td><span class='badge badge-{g_cls}'>{g_label}</span></td>"
            f"<td>{g.score:.4f}</td>"
            f"<td>{_esc(g.reason)}</td>"
            f"<td><code class='small'>{_esc(details_json[:300])}</code></td>"
            "</tr>"
        )

    cleaning = case.output_summary.get("cleaning_summary")
    cleaning_html = ""
    if isinstance(cleaning, dict) and cleaning:
        pills = "".join(
            f"<span class='pill'>{_esc(k)}: <strong>{_esc(v)}</strong></span>"
            for k, v in cleaning.items()
        )
        cleaning_html = f"<h4>清洗统计 (cleaning_summary)</h4><div class='pill-row'>{pills}</div>"

    failures = case.output_summary.get("sample_failures")
    failures_html = ""
    if isinstance(failures, list) and failures:
        f_items = "".join(
            f"<li><strong>{_esc(item.get('reason', ''))}</strong>"
            f"{(' — ' + _esc(item.get('excerpt', ''))) if item.get('excerpt') else ''}</li>"
            for item in failures
            if isinstance(item, dict)
        )
        failures_html = f"<h4>失败样本明细（前 {len(failures)} 条）</h4><ul class='fail-list'>{f_items}</ul>"

    err_html = (
        f"<div class='error-box'><strong>异常信息：</strong>{_esc(case.error_message)}</div>"
        if case.error_message
        else ""
    )

    preview = case.output_summary.get("canonical_text_preview") or ""
    preview_len = case.output_summary.get("canonical_text_length", len(preview))
    preview_html = (
        f"<h4>标准干净文本预览（共 {_esc(preview_len)} 字符，展示前 {len(preview)} 字符）</h4>"
        f"<pre class='preview'>{_esc(preview)}</pre>"
        if preview
        else "<p class='muted'>无标准干净文本输出。</p>"
    )

    open_attr = " open" if not case.passed else ""
    return (
        f"<details class='case-card case-{status_cls}'{open_attr}>"
        "<summary>"
        f"<span class='badge badge-{status_cls}'>{status_label}</span>"
        f"<code class='case-id'>{_esc(case.case_id)}</code>"
        f"<span class='tags'>{tags_html}</span>"
        f"<span class='case-metrics'>Score: <strong>{case.overall_score:.4f}</strong> | "
        f"Q: {q_cnt} | F: {f_cnt} | {dur:.1f} ms</span>"
        "</summary>"
        "<div class='case-body'>"
        f"{err_html}"
        "<h4>打分器明细</h4>"
        "<table><thead><tr><th>Grader</th><th>结果</th><th>得分</th><th>原因</th><th>详情</th></tr></thead>"
        f"<tbody>{''.join(grade_rows)}</tbody></table>"
        f"{cleaning_html}"
        f"{failures_html}"
        f"{preview_html}"
        "</div>"
        "</details>"
    )


def render_html_report(record: RunRecord, diff: DiffReport | None = None) -> str:
    """Render a fully self-contained single-file HTML dashboard with zero external assets."""
    s = record.overall_summary
    total_cases = int(s.get("total_cases", len(record.cases)))
    passed_cases = int(s.get("passed_cases", 0))
    pass_rate = float(s.get("pass_rate", 0.0)) * 100
    avg_score = float(s.get("avg_score", 0.0))
    total_q = int(s.get("total_questions", 0))
    total_f = int(s.get("total_failures", 0))
    total_dedup = int(s.get("total_duplicate_skipped", 0))
    total_dur = float(s.get("total_duration_ms", 0.0))

    tag_rows = "".join(
        "<tr>"
        f"<td><span class='tag'>{_esc(ts.tag)}</span></td>"
        f"<td>{ts.case_count}</td>"
        f"<td>{ts.passed_count}</td>"
        f"<td>{ts.pass_rate * 100:.1f}%</td>"
        f"<td><strong>{ts.avg_score:.4f}</strong></td>"
        f"<td>{ts.total_questions}</td>"
        f"<td>{ts.total_failures}</td>"
        "</tr>"
        for ts in record.tag_summaries
    )

    diff_section = _render_diff_section(diff) if diff is not None else ""
    case_cards = "".join(_render_case_detail(case) for case in record.cases)
    config_json = json.dumps(record.config_snapshot, ensure_ascii=False, indent=2)

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Eval Harness Report - {_esc(record.run_id)}</title>
<style>
  :root {{
    --bg: #f6f8fa; --surface: #ffffff; --border: #d0d7de; --text: #1f2328; --muted: #59636e;
    --pass: #1a7f37; --pass-bg: #dafbe1; --fail: #cf222e; --fail-bg: #ffebe9;
    --warn: #9a6700; --warn-bg: #fff8c5; --accent: #0969da;
  }}
  * {{ box-sizing: border-box; }}
  body {{ margin: 0; padding: 24px; background: var(--bg); color: var(--text); font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "PingFang SC", "Microsoft YaHei", sans-serif; line-height: 1.5; }}
  .container {{ max-width: 1180px; margin: 0 auto; }}
  header {{ background: var(--surface); border: 1px solid var(--border); border-radius: 10px; padding: 20px 24px; margin-bottom: 18px; }}
  header h1 {{ margin: 0 0 8px 0; font-size: 22px; }}
  .meta {{ color: var(--muted); font-size: 13px; display: flex; flex-wrap: wrap; gap: 14px; }}
  .card {{ background: var(--surface); border: 1px solid var(--border); border-radius: 10px; padding: 18px 20px; margin-bottom: 18px; }}
  .card h2 {{ margin: 0 0 14px 0; font-size: 17px; }}
  .card h3 {{ margin: 16px 0 8px 0; font-size: 15px; }}
  .kpi-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 12px; margin-bottom: 14px; }}
  .kpi {{ border: 1px solid var(--border); border-radius: 8px; padding: 12px 14px; background: #fbfcfd; }}
  .kpi-success {{ border-color: #82cfa0; background: var(--pass-bg); }}
  .kpi-danger {{ border-color: #f3a1a8; background: var(--fail-bg); }}
  .kpi-label {{ font-size: 12px; color: var(--muted); }}
  .kpi-value {{ font-size: 20px; font-weight: 700; margin-top: 4px; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 13px; margin-top: 6px; }}
  th, td {{ border: 1px solid var(--border); padding: 8px 10px; text-align: left; vertical-align: top; }}
  th {{ background: #f3f5f8; font-weight: 600; }}
  tr.diff-regressed {{ background: #fff0ef; }}
  tr.diff-improved {{ background: #eefcf2; }}
  .badge {{ display: inline-block; padding: 2px 8px; border-radius: 999px; font-size: 11px; font-weight: 700; letter-spacing: 0.3px; }}
  .badge-pass, .badge-improved {{ background: var(--pass-bg); color: var(--pass); }}
  .badge-fail, .badge-err, .badge-regressed {{ background: var(--fail-bg); color: var(--fail); }}
  .badge-added, .badge-removed, .badge-unchanged {{ background: var(--warn-bg); color: var(--warn); }}
  .tag {{ display: inline-block; background: #eef2f6; color: #324050; border-radius: 6px; padding: 1px 7px; font-size: 12px; margin-right: 4px; }}
  .case-card {{ border: 1px solid var(--border); border-radius: 8px; margin-bottom: 10px; background: var(--surface); overflow: hidden; }}
  .case-card.case-fail, .case-card.case-err {{ border-left: 4px solid var(--fail); }}
  .case-card.case-pass {{ border-left: 4px solid var(--pass); }}
  .case-card summary {{ cursor: pointer; padding: 12px 14px; display: flex; align-items: center; gap: 10px; flex-wrap: wrap; list-style: none; background: #fafbfc; }}
  .case-card summary::-webkit-details-marker {{ display: none; }}
  .case-id {{ font-weight: 600; font-size: 14px; }}
  .case-metrics {{ margin-left: auto; font-size: 13px; color: var(--muted); }}
  .case-body {{ padding: 14px 16px; border-top: 1px solid var(--border); }}
  .case-body h4 {{ margin: 12px 0 6px 0; font-size: 13px; color: var(--muted); }}
  .pill-row {{ display: flex; flex-wrap: wrap; gap: 8px; }}
  .pill {{ background: #f3f5f8; border: 1px solid var(--border); border-radius: 6px; padding: 3px 8px; font-size: 12px; }}
  .preview {{ background: #f6f8fa; border: 1px solid var(--border); border-radius: 6px; padding: 12px; font-size: 12px; white-space: pre-wrap; word-break: break-word; max-height: 360px; overflow: auto; }}
  .error-box {{ background: var(--fail-bg); color: var(--fail); border: 1px solid #f3a1a8; border-radius: 6px; padding: 10px 12px; margin-bottom: 10px; font-size: 13px; }}
  .fail-list {{ margin: 4px 0; padding-left: 18px; font-size: 13px; }}
  .muted {{ color: var(--muted); font-size: 13px; }}
  code.small {{ font-size: 11px; color: var(--muted); word-break: break-all; }}
</style>
</head>
<body>
<div class="container">
  <header>
    <h1>测评报告 &middot; {_esc(record.target_name)}</h1>
    <div class="meta">
      <span><strong>Run ID:</strong> <code>{_esc(record.run_id)}</code></span>
      <span><strong>Mode:</strong> <code>{_esc(record.mode)}</code></span>
      <span><strong>App Version:</strong> <code>{_esc(record.app_version)}</code></span>
      <span><strong>Git SHA:</strong> <code>{_esc(record.git_sha)}</code></span>
      <span><strong>Created:</strong> {_esc(record.created_at)}</span>
      <span><strong>Dataset:</strong> <code>{_esc(record.dataset_path)}</code></span>
    </div>
  </header>

  <section class="card">
    <h2>总览指标</h2>
    <div class="kpi-grid">
      <div class="kpi"><div class="kpi-label">总样本数</div><div class="kpi-value">{total_cases}</div></div>
      <div class="kpi {'kpi-success' if passed_cases == total_cases and total_cases > 0 else ''}"><div class="kpi-label">通过率</div><div class="kpi-value">{pass_rate:.1f}% ({passed_cases}/{total_cases})</div></div>
      <div class="kpi"><div class="kpi-label">平均得分</div><div class="kpi-value">{avg_score:.4f}</div></div>
      <div class="kpi"><div class="kpi-label">总提取题数</div><div class="kpi-value">{total_q}</div></div>
      <div class="kpi {'kpi-danger' if total_f > 0 else ''}"><div class="kpi-label">总失败数</div><div class="kpi-value">{total_f}</div></div>
      <div class="kpi"><div class="kpi-label">去重跳过</div><div class="kpi-value">{total_dedup}</div></div>
      <div class="kpi"><div class="kpi-label">总耗时</div><div class="kpi-value">{total_dur:.1f} ms</div></div>
    </div>
  </section>

  {diff_section}

  <section class="card">
    <h2>按标签分层统计</h2>
    <table>
      <thead><tr><th>标签</th><th>样本数</th><th>通过数</th><th>通过率</th><th>平均分</th><th>总题数</th><th>总失败数</th></tr></thead>
      <tbody>{tag_rows}</tbody>
    </table>
  </section>

  <section class="card">
    <h2>样本明细（共 {len(record.cases)} 条，失败样本默认展开）</h2>
    {case_cards}
  </section>

  <section class="card">
    <details>
      <summary><strong>运行配置快照 (config_snapshot)</strong></summary>
      <pre class="preview">{_esc(config_json)}</pre>
    </details>
  </section>
</div>
</body>
</html>
"""
