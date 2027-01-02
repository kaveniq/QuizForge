"""v0.4.1 QA: numbered underscore blanks — parse, validate, judge, pipeline match (FR-04 / FR-06 / FR-07)."""

from __future__ import annotations

import re

import pytest

from quizforge.domain.answer_format import (
    BLANK_PLACEHOLDER,
    count_blanks,
    normalize_blank_placeholders,
    store_answer,
)
from quizforge.domain.enums import QuestionType
from quizforge.domain.judge import judge_answer
from quizforge.domain.validators import validate_question
from quizforge.pipeline.rules import parse_rule
from quizforge.pipeline.runner import _match_text

_NAIVE_UNDERSCORE = re.compile(r"_{3,}")

_EXAM_63 = (
    "63、海陆___1___交界___2___地带___3___资源丰富，生物多样性高，自然景观独特。"
)
_RULE_63 = f"{_EXAM_63}\n答案:生物；矿产；旅游"


def test_numbered_blanks_are_three_not_six_on_exam_style_stem():
    assert len(_NAIVE_UNDERSCORE.findall(_EXAM_63)) == 6
    assert count_blanks(_EXAM_63) == 3


def test_count_blanks_mixed_numbered_and_plain_placeholders():
    stem = "首___1___尾____中间____2____和___ 3 ___"
    assert count_blanks(stem) == 4


@pytest.mark.parametrize(
    "fragment",
    [
        "___1___",
        "____2____",
        "___ 3 ___",
        "____",
    ],
)
def test_each_placeholder_form_counts_as_single_blank(fragment: str):
    assert count_blanks(f"前后{fragment}结束") == 1


def test_normalize_blank_placeholders_collapses_to_canonical():
    normalized = normalize_blank_placeholders(_EXAM_63)
    assert normalized.count(BLANK_PLACEHOLDER) == 3
    assert "___1___" not in normalized


def test_parse_rule_recognizes_three_numbered_blanks():
    candidate = parse_rule(_RULE_63)
    assert candidate is not None
    assert candidate.type == QuestionType.FILL_BLANK
    assert count_blanks(candidate.stem) == 3
    assert candidate.stem.count(BLANK_PLACEHOLDER) == 3
    assert candidate.answer == [["生物"], ["矿产"], ["旅游"]]


def test_validate_question_passes_v9_for_three_blanks():
    candidate = parse_rule(_RULE_63)
    assert candidate is not None
    violations = validate_question({
        "type": candidate.type.value,
        "stem": candidate.stem,
        "options": candidate.options,
        "answer": candidate.answer,
    })
    assert violations == []


def test_judge_fill_blank_three_blanks_precisely():
    candidate = parse_rule(_RULE_63)
    assert candidate is not None
    correct = candidate.answer
    result = judge_answer(QuestionType.FILL_BLANK, correct, ["生物", "矿产", "旅游"])
    assert result.blank_results == [True, True, True]
    assert result.is_correct is True

    wrong = judge_answer(QuestionType.FILL_BLANK, correct, ["生物", "矿产", "错误"])
    assert wrong.blank_results == [True, True, False]
    assert wrong.is_correct is False
    assert len(wrong.blank_results or []) == 3


def test_pipeline_reidentify_stem_matches_after_blank_normalization():
    numbered = normalize_blank_placeholders(_EXAM_63)
    assert _match_text(_EXAM_63) == _match_text(numbered)
    assert count_blanks(_EXAM_63) == count_blanks(numbered)


def test_judge_uses_stored_json_with_three_blank_arrays():
    candidate = parse_rule(_RULE_63)
    assert candidate is not None
    payload = store_answer(candidate.answer)
    result = judge_answer(
        QuestionType.FILL_BLANK,
        candidate.answer,
        ["生物", "矿产", "旅游"],
    )
    assert result.normalized_correct_answer == payload