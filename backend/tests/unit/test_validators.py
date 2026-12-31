"""Independent QA unit tests for ``quizforge/domain/validators.py``.

Pure unit tests (no database, no IO). They lock V1..V8 of
``docs/04-question-schema.md`` §3, cover every required case ``T-V01``..``T-V09``
(docs/07-testing.md §3.2), and add adversarial coverage for invalid types,
malformed options, malformed answers and ``resolve_review_status`` (V7).
"""

import pytest

from quizforge.domain.enums import QuestionType, ReviewStatus
from quizforge.domain.schemas import Option, QuestionCandidate, QuestionPatch
from quizforge.domain.validators import (
    ValidationViolation,
    resolve_review_status,
    validate_question,
    validate_question_or_raise,
)
from quizforge.errors import ErrorCode, QuizForgeError


def codes(violations: list[ValidationViolation]) -> list[str]:
    return [violation.code for violation in violations]


AB = [{"key": "A", "text": "选项甲"}, {"key": "B", "text": "选项乙"}]
ABC = [
    {"key": "A", "text": "甲"},
    {"key": "B", "text": "乙"},
    {"key": "C", "text": "丙"},
]


# ---------------------------------------------------------------------------
# Required contract cases T-V01 .. T-V09 (docs/07-testing.md §3.2)
# ---------------------------------------------------------------------------

def test_T_V01_valid_single_passes():
    violations = validate_question(
        {"type": "single", "stem": "下列选项中正确的是？", "options": AB, "answer": "A"}
    )
    assert violations == []


@pytest.mark.parametrize("stem", ["", "   "])
def test_T_V02_blank_stem_is_v2(stem):
    violations = validate_question(
        {"type": "single", "stem": stem, "options": AB, "answer": "A"}
    )
    assert codes(violations) == ["V2"]


def test_T_V02_missing_stem_is_v2():
    violations = validate_question(
        {"type": "single", "options": AB, "answer": "A"}
    )
    assert codes(violations) == ["V2"]


def test_T_V03_single_answer_not_in_options_is_v4():
    violations = validate_question(
        {"type": "single", "stem": "正确选项是？", "options": AB, "answer": "Z"}
    )
    assert codes(violations) == ["V4"]


def test_T_V04_multiple_answer_with_single_key_is_v5():
    violations = validate_question(
        {"type": "multiple", "stem": "正确选项有？", "options": AB, "answer": "A"}
    )
    assert codes(violations) == ["V5"]


def test_T_V05_duplicate_option_keys_is_v3():
    violations = validate_question(
        {
            "type": "single",
            "stem": "正确选项是？",
            "options": [{"key": "A", "text": "甲"}, {"key": "A", "text": "乙"}],
            "answer": "A",
        }
    )
    assert codes(violations) == ["V3"]


def test_T_V06_judge_with_non_empty_options_is_v6():
    violations = validate_question(
        {
            "type": "judge",
            "stem": "地球绕太阳运行。",
            "options": [{"key": "A", "text": "对"}, {"key": "B", "text": "错"}],
            "answer": "true",
        }
    )
    assert codes(violations) == ["V6"]


def test_T_V07_judge_answer_shi_is_v6():
    violations = validate_question(
        {"type": "judge", "stem": "地球绕太阳运行。", "options": [], "answer": "是"}
    )
    assert codes(violations) == ["V6"]


@pytest.mark.parametrize("stem", ["A. 下列选项中正确的是？", "B、下列选项中正确的是？", "C) 下列…", "D．下列…"])
def test_T_V08_stem_starting_with_option_prefix_is_v8(stem):
    violations = validate_question(
        {"type": "single", "stem": stem, "options": AB, "answer": "A"}
    )
    assert codes(violations) == ["V8"]


def test_T_V09_empty_answer_passes_and_stays_unverified():
    violations = validate_question(
        {"type": "single", "stem": "正确选项是？", "options": AB, "answer": ""}
    )
    assert violations == []
    assert resolve_review_status("", True) is ReviewStatus.UNVERIFIED


# ---------------------------------------------------------------------------
# Adversarial coverage
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("bad_type", ["essay", "fill", 123, None])
def test_invalid_type_is_v1(bad_type):
    violations = validate_question(
        {"type": bad_type, "stem": "题干", "options": [], "answer": ""}
    )
    assert "V1" in codes(violations)


def test_options_less_than_two_is_v3():
    violations = validate_question(
        {"type": "single", "stem": "正确选项是？", "options": [{"key": "A", "text": "甲"}], "answer": "A"}
    )
    assert codes(violations) == ["V3"]


def test_options_not_a_list_is_v3():
    violations = validate_question(
        {"type": "multiple", "stem": "正确选项有？", "options": {}, "answer": ""}
    )
    assert codes(violations) == ["V3"]


def test_option_item_of_unexpected_type_is_v3():
    violations = validate_question(
        {"type": "multiple", "stem": "正确选项有？", "options": ["A", "B"], "answer": ""}
    )
    assert codes(violations) == ["V3"]


def test_non_az_option_key_is_v3():
    violations = validate_question(
        {
            "type": "single",
            "stem": "正确选项是？",
            "options": [{"key": "a", "text": "甲"}, {"key": "B", "text": "乙"}],
            "answer": "B",
        }
    )
    assert codes(violations) == ["V3"]


def test_empty_option_text_is_v3():
    violations = validate_question(
        {
            "type": "single",
            "stem": "正确选项是？",
            "options": [{"key": "A", "text": ""}, {"key": "B", "text": "乙"}],
            "answer": "A",
        }
    )
    assert codes(violations) == ["V3"]


def test_single_answer_longer_than_one_is_v4():
    violations = validate_question(
        {"type": "single", "stem": "正确选项是？", "options": AB, "answer": "AB"}
    )
    assert "V4" in codes(violations)


def test_single_non_string_answer_is_v4():
    violations = validate_question(
        {"type": "single", "stem": "正确选项是？", "options": AB, "answer": None}
    )
    assert "V4" in codes(violations)


@pytest.mark.parametrize("answer", ["C,A", "A,A", "A,Z"])
def test_multiple_invalid_answer_is_v5(answer):
    violations = validate_question(
        {"type": "multiple", "stem": "正确选项有？", "options": ABC, "answer": answer}
    )
    assert "V5" in codes(violations)


def test_multiple_non_string_answer_is_v5():
    violations = validate_question(
        {"type": "multiple", "stem": "正确选项有？", "options": AB, "answer": None}
    )
    assert "V5" in codes(violations)


def test_valid_multiple_passes():
    violations = validate_question(
        {"type": "multiple", "stem": "正确选项有？", "options": ABC, "answer": "A,C"}
    )
    assert violations == []


@pytest.mark.parametrize("answer", ["true", "false", ""])
def test_judge_valid_answer_with_empty_options_passes(answer):
    violations = validate_question(
        {"type": "judge", "stem": "地球绕太阳运行。", "options": [], "answer": answer}
    )
    assert violations == []


def test_multiple_empty_answer_passes():
    violations = validate_question(
        {"type": "multiple", "stem": "正确选项有？", "options": AB, "answer": ""}
    )
    assert violations == []


def test_resolve_review_status_corrected_when_nonempty_and_edited():
    assert resolve_review_status("A", True) is ReviewStatus.CORRECTED


def test_resolve_review_status_unverified_when_empty_edited():
    assert resolve_review_status("", True) is ReviewStatus.UNVERIFIED


def test_resolve_review_status_unverified_when_not_edited():
    assert resolve_review_status("A", False) is ReviewStatus.UNVERIFIED


# ---------------------------------------------------------------------------
# validate_question_or_raise + base merge + payload variants
# ---------------------------------------------------------------------------

def test_validate_question_or_raise_passes_on_valid():
    validate_question_or_raise(
        {"type": "single", "stem": "正确选项是？", "options": AB, "answer": "A"}
    )


def test_validate_question_or_raise_raises_with_violation_codes():
    with pytest.raises(QuizForgeError) as exc_info:
        validate_question_or_raise(
            {"type": "judge", "stem": "地球绕太阳运行。", "options": [], "answer": "是"}
        )
    assert exc_info.value.code is ErrorCode.QUESTION_VALIDATION_FAILED
    assert exc_info.value.detail == {"violations": ["V6"]}


def test_validate_with_base_merges_partial_patch():
    base = {
        "type": "single",
        "stem": "原题干",
        "options": AB,
        "answer": "A",
    }
    patch = QuestionPatch(stem="新题干")
    violations = validate_question(patch, base=base)
    assert violations == []


def test_validate_question_candidate_payload():
    candidate = QuestionCandidate(
        type=QuestionType.SINGLE,
        stem="正确选项是？",
        options=[Option(key="A", text="甲"), Option(key="B", text="乙")],
        answer="A",
        analysis="",
    )
    assert validate_question(candidate) == []


def test_options_as_option_instances_pass():
    # A raw dict whose options are Option instances (not mappings) is supported.
    violations = validate_question(
        {
            "type": "single",
            "stem": "正确选项是？",
            "options": [Option(key="A", text="甲"), Option(key="B", text="乙")],
            "answer": "A",
        }
    )
    assert violations == []


def test_validation_violation_fields():
    violation = ValidationViolation(code="V8", message="题干不得以选项标识开头")
    assert violation.code == "V8"
    assert violation.message == "题干不得以选项标识开头"
