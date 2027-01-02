"""Pluggable deterministic Code Graders and LLM-as-a-Judge abstract placeholder."""

from __future__ import annotations

import re
import unicodedata
from abc import ABC, abstractmethod
from collections import Counter
from typing import Any

from eval_harness.schema import EvalCase, GradeResult, TargetResult

_ZERO_WIDTH_CHARS = frozenset({
    "\u200b",
    "\u200c",
    "\u200d",
    "\u200e",
    "\u200f",
    "\u2060",
    "\ufeff",
    "\u00ad",
    "\u180e",
    "\ufffe",
    "\uffff",
})
_PUNCT_AND_SPACE = re.compile(r"[\s,，、;；.。:：!！?？()（）\[\]【】\"'“”‘’|]+")
_JUDGE_ALIASES: dict[str, str] = {
    "正确": "true",
    "对": "true",
    "是": "true",
    "√": "true",
    "true": "true",
    "t": "true",
    "错误": "false",
    "错": "false",
    "否": "false",
    "×": "false",
    "false": "false",
    "f": "false",
}


def _normalize_stem(text: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", text).split()).casefold()


def _flatten_answer(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, list):
        parts: list[str] = []
        for item in value:
            if isinstance(item, list):
                parts.append("|".join(str(alt) for alt in item))
            else:
                parts.append(str(item))
        return ";".join(parts)
    return str(value)


def _normalize_answer_token(value: Any) -> str:
    raw = unicodedata.normalize("NFKC", _flatten_answer(value)).strip().casefold()
    if raw in _JUDGE_ALIASES:
        return _JUDGE_ALIASES[raw]
    compact = _PUNCT_AND_SPACE.sub("", raw)
    if compact in _JUDGE_ALIASES:
        return _JUDGE_ALIASES[compact]
    return compact


def _extract_questions(result: TargetResult) -> list[dict[str, Any]]:
    raw = result.output.get("questions")
    if isinstance(raw, list):
        return [item for item in raw if isinstance(item, dict)]
    return []


def _extract_question_count(result: TargetResult) -> int:
    if isinstance(result.output.get("questions"), list):
        return len(result.output["questions"])
    metric_val = result.metrics.get("question_count")
    return int(metric_val) if isinstance(metric_val, (int, float)) else 0


def _extract_failure_count(result: TargetResult) -> int:
    if isinstance(result.output.get("failures"), list):
        return len(result.output["failures"])
    metric_val = result.metrics.get("failure_count")
    return int(metric_val) if isinstance(metric_val, (int, float)) else 0


class BaseGrader(ABC):
    """Abstract base class for all deterministic and soft graders."""

    name: str = "unnamed-grader"

    @abstractmethod
    def grade(self, case: EvalCase, result: TargetResult) -> GradeResult:
        """Evaluate a TargetResult against an EvalCase."""


class ExecutionGrader(BaseGrader):
    """Checks that the target ran without crashing or returning an error status."""

    name = "execution"

    def grade(self, case: EvalCase, result: TargetResult) -> GradeResult:
        if result.status == "ok" and not result.error_message:
            return GradeResult(
                grader_name=self.name,
                passed=True,
                score=1.0,
                reason="执行成功，无崩溃异常",
                details={"status": result.status},
            )
        return GradeResult(
            grader_name=self.name,
            passed=False,
            score=0.0,
            reason=f"执行失败: {result.error_message or result.status}",
            details={"status": result.status, "error_message": result.error_message},
        )


class QuestionCountGrader(BaseGrader):
    """Validates extracted question counts and optional type distribution against ExpectedSpec."""

    name = "question_count"

    def grade(self, case: EvalCase, result: TargetResult) -> GradeResult:
        if result.status != "ok":
            return GradeResult(
                grader_name=self.name,
                passed=False,
                score=0.0,
                reason="被测对象执行失败，无法校验题数",
                details={"actual_count": 0},
            )

        actual = _extract_question_count(result)
        questions = _extract_questions(result)
        expected = case.expected
        has_constraints = expected is not None and any(
            value is not None
            for value in (
                expected.expected_question_count,
                expected.min_questions,
                expected.max_questions,
                expected.expected_types,
            )
        )
        if not has_constraints:
            passed = actual > 0
            return GradeResult(
                grader_name=self.name,
                passed=passed,
                score=1.0 if passed else 0.0,
                reason=(
                    f"无题数预期，实际抽取 {actual} 题（非空通过）"
                    if passed
                    else "无题数预期，但抽取题数为 0"
                ),
                details={"actual_count": actual},
            )

        assert expected is not None
        reasons: list[str] = []
        sub_scores: list[float] = []
        passed = True

        # 1. Exact count or min/max range validation
        if (
            expected.expected_question_count is not None
            and expected.min_questions is None
            and expected.max_questions is None
        ):
            target_count = expected.expected_question_count
            if target_count == 0:
                count_passed = actual == 0
                count_score = 1.0 if count_passed else 0.0
            else:
                count_passed = actual == target_count
                count_score = (
                    1.0
                    if count_passed
                    else min(actual, target_count) / max(actual, target_count)
                )
            sub_scores.append(count_score)
            if not count_passed:
                passed = False
                reasons.append(f"预期题数 {target_count}，实际 {actual}")
            else:
                reasons.append(f"题数精确命中 {actual}/{target_count}")
        elif expected.min_questions is not None or expected.max_questions is not None:
            min_q = expected.min_questions
            max_q = expected.max_questions
            count_passed = True
            count_score = 1.0
            if min_q is not None and actual < min_q:
                count_passed = False
                count_score = (actual / min_q) if min_q > 0 else 1.0
                reasons.append(f"实际题数 {actual} 低于下限 {min_q}")
            if max_q is not None and actual > max_q:
                count_passed = False
                over_score = (max_q / actual) if actual > 0 else 0.0
                count_score = min(count_score, over_score)
                reasons.append(f"实际题数 {actual} 超过上限 {max_q}")
            if count_passed:
                bounds = f"[{min_q if min_q is not None else 0}, {max_q if max_q is not None else '∞'}]"
                reasons.append(f"实际题数 {actual} 落入预期区间 {bounds}")
            sub_scores.append(count_score)
            if not count_passed:
                passed = False

        # 2. Optional per-type count validation
        type_counts = dict(Counter(str(q.get("type", "unknown")) for q in questions))
        if expected.expected_types is not None:
            type_mismatches: list[str] = []
            type_scores: list[float] = []
            for q_type, exp_n in expected.expected_types.items():
                got_n = type_counts.get(q_type, 0)
                if exp_n == 0:
                    type_scores.append(1.0 if got_n == 0 else 0.0)
                else:
                    type_scores.append(min(got_n, exp_n) / max(got_n, exp_n))
                if got_n != exp_n:
                    type_mismatches.append(f"{q_type}: 预期 {exp_n} 实际 {got_n}")
            if type_scores:
                sub_scores.append(sum(type_scores) / len(type_scores))
            if type_mismatches:
                passed = False
                reasons.append("题型分布偏差(" + "; ".join(type_mismatches) + ")")
            else:
                reasons.append("题型分布完全匹配")

        final_score = sum(sub_scores) / len(sub_scores) if sub_scores else 1.0
        return GradeResult(
            grader_name=self.name,
            passed=passed,
            score=final_score,
            reason="；".join(reasons),
            details={
                "actual_count": actual,
                "expected_question_count": expected.expected_question_count,
                "min_questions": expected.min_questions,
                "max_questions": expected.max_questions,
                "type_counts": type_counts,
                "expected_types": expected.expected_types,
            },
        )


class FailureRateGrader(BaseGrader):
    """Validates failure counts and failure rate thresholds."""

    name = "failure_rate"

    def grade(self, case: EvalCase, result: TargetResult) -> GradeResult:
        if result.status != "ok":
            return GradeResult(
                grader_name=self.name,
                passed=False,
                score=0.0,
                reason="被测对象执行失败，无法统计失败率",
                details={},
            )

        q_count = _extract_question_count(result)
        f_count = _extract_failure_count(result)
        total = q_count + f_count
        failure_rate = (f_count / total) if total > 0 else 0.0

        expected = case.expected
        max_failures = expected.max_failures if expected is not None else None
        max_failure_rate = expected.max_failure_rate if expected is not None else None

        details = {
            "question_count": q_count,
            "failure_count": f_count,
            "failure_rate": round(failure_rate, 4),
            "max_failures": max_failures,
            "max_failure_rate": max_failure_rate,
        }

        if max_failures is None and max_failure_rate is None:
            score = max(0.0, 1.0 - failure_rate)
            return GradeResult(
                grader_name=self.name,
                passed=True,
                score=score,
                reason=f"无失败阈值约束，失败 {f_count} 条（失败率 {failure_rate:.1%}）",
                details=details,
            )

        violations: list[str] = []
        if max_failures is not None and f_count > max_failures:
            violations.append(f"失败数 {f_count} > 上限 {max_failures}")
        if max_failure_rate is not None and failure_rate > max_failure_rate:
            violations.append(f"失败率 {failure_rate:.1%} > 上限 {max_failure_rate:.1%}")

        passed = not violations
        score = 1.0 if passed else max(0.0, 1.0 - failure_rate)
        reason = (
            f"失败数 {f_count}（失败率 {failure_rate:.1%}）满足阈值要求"
            if passed
            else "；".join(violations)
        )
        return GradeResult(
            grader_name=self.name,
            passed=passed,
            score=score,
            reason=reason,
            details=details,
        )


class SpotCheckGrader(BaseGrader):
    """Checks lightweight spot-check assertions against extracted questions."""

    name = "spot_check"

    def grade(self, case: EvalCase, result: TargetResult) -> GradeResult:
        if result.status != "ok":
            return GradeResult(
                grader_name=self.name,
                passed=False,
                score=0.0,
                reason="被测对象执行失败，无法执行抽查点校验",
                details={"total": 0, "matched": 0, "mismatches": []},
            )

        checks = case.expected.spot_checks if case.expected is not None else []
        if not checks:
            return GradeResult(
                grader_name=self.name,
                passed=True,
                score=1.0,
                reason="未配置抽查点，默认通过",
                details={"total": 0, "matched": 0, "mismatches": []},
            )

        questions = _extract_questions(result)
        indexed = [(_normalize_stem(str(q.get("stem", ""))), q) for q in questions]

        matched = 0
        mismatches: list[dict[str, Any]] = []
        for check in checks:
            needle = _normalize_stem(check.stem_contains)
            candidates = [q for norm_stem, q in indexed if needle and needle in norm_stem]
            if not candidates:
                mismatches.append(
                    {
                        "stem_contains": check.stem_contains,
                        "issue": "未找到包含该题干片段的题目",
                        "expected_answer": check.expected_answer,
                        "expected_type": check.expected_type,
                    }
                )
                continue

            hit = False
            last_actual: dict[str, Any] = {}
            for cand in candidates:
                actual_type = str(cand.get("type", ""))
                actual_answer = cand.get("answer")
                type_ok = (
                    check.expected_type is None
                    or actual_type.casefold() == check.expected_type.casefold()
                )
                answer_ok = (
                    check.expected_answer is None
                    or _normalize_answer_token(actual_answer)
                    == _normalize_answer_token(check.expected_answer)
                )
                if type_ok and answer_ok:
                    hit = True
                    break
                last_actual = {
                    "actual_type": actual_type,
                    "actual_answer": actual_answer,
                }

            if hit:
                matched += 1
            else:
                mismatches.append(
                    {
                        "stem_contains": check.stem_contains,
                        "issue": "题干命中但答案或题型不匹配",
                        "expected_answer": check.expected_answer,
                        "expected_type": check.expected_type,
                        **last_actual,
                    }
                )

        total = len(checks)
        passed = matched == total
        score = matched / total
        reason = (
            f"抽查点全部命中 ({matched}/{total})"
            if passed
            else f"抽查点命中 {matched}/{total}，失配 {len(mismatches)} 项"
        )
        return GradeResult(
            grader_name=self.name,
            passed=passed,
            score=score,
            reason=reason,
            details={"total": total, "matched": matched, "mismatches": mismatches},
        )


class CanonicalQualityGrader(BaseGrader):
    """Checks canonical_text non-emptiness, absence of zero-width chars, and non-empty stems."""

    name = "canonical_quality"

    def grade(self, case: EvalCase, result: TargetResult) -> GradeResult:
        if result.status != "ok":
            return GradeResult(
                grader_name=self.name,
                passed=False,
                score=0.0,
                reason="被测对象执行失败，无法检查标准文本质量",
                details={},
            )

        canonical = result.output.get("canonical_text")
        canonical_str = canonical if isinstance(canonical, str) else ""
        canonical_non_empty = bool(canonical_str.strip())
        zero_width_count = sum(1 for ch in canonical_str if ch in _ZERO_WIDTH_CHARS)
        no_zero_width = zero_width_count == 0

        questions = _extract_questions(result)
        empty_stem_count = sum(
            1 for q in questions if not isinstance(q.get("stem"), str) or not q["stem"].strip()
        )
        no_empty_stems = empty_stem_count == 0

        checks_passed = int(canonical_non_empty) + int(no_zero_width) + int(no_empty_stems)
        passed = checks_passed == 3
        score = checks_passed / 3.0

        issues: list[str] = []
        if not canonical_non_empty:
            issues.append("canonical_text 为空")
        if not no_zero_width:
            issues.append(f"残留 {zero_width_count} 个不可见/零宽字符")
        if not no_empty_stems:
            issues.append(f"存在 {empty_stem_count} 道空题干题目")

        reason = "标准文本与题干质量检查全部通过" if passed else "；".join(issues)
        return GradeResult(
            grader_name=self.name,
            passed=passed,
            score=score,
            reason=reason,
            details={
                "canonical_non_empty": canonical_non_empty,
                "canonical_length": len(canonical_str),
                "zero_width_count": zero_width_count,
                "empty_stem_count": empty_stem_count,
            },
        )


class BaseLLMJudgeGrader(BaseGrader, ABC):
    """Abstract extension placeholder for future LLM-as-a-Judge soft graders (zero SDK coupling)."""

    @property
    @abstractmethod
    def judge_prompt_template(self) -> str:
        """Return the prompt template for the LLM judge."""

    @abstractmethod
    def evaluate_with_llm(
        self, prompt: str, case: EvalCase, result: TargetResult,
    ) -> GradeResult:
        """Invoke a configured model judge and return a structured GradeResult."""

    def render_prompt(self, case: EvalCase, result: TargetResult) -> str:
        return self.judge_prompt_template.format(
            case_id=case.id,
            status=result.status,
            output=result.output,
            metrics=result.metrics,
        )

    def grade(self, case: EvalCase, result: TargetResult) -> GradeResult:
        prompt = self.render_prompt(case, result)
        return self.evaluate_with_llm(prompt, case, result)


def default_graders() -> list[BaseGrader]:
    """Return the 5 built-in zero-cost deterministic Code Graders."""
    return [
        ExecutionGrader(),
        QuestionCountGrader(),
        FailureRateGrader(),
        SpotCheckGrader(),
        CanonicalQualityGrader(),
    ]
