"""Independent QA unit tests for ``quizforge/domain/judge.py``.

Pure unit tests (no database, no IO, no network). They lock the contract of
``docs/04-question-schema.md`` §4 (7-step fixed normalization order) and §5
(judging rules), cover every required case ``T-J01``..``T-J14``, exercise every
branch of ``judge.py`` for 100% branch coverage, and verify the NFR-01
extensibility point (the type-dispatch table) without permanently mutating
global state.
"""

import pytest

from quizforge.domain import judge
from quizforge.domain.enums import SUBJECTIVE_TYPES, QuestionType
from quizforge.domain.judge import (
    JUDGE_HANDLERS,
    JudgeResult,
    judge_answer,
    normalize_answer,
    register_judge_handler,
)

SINGLE = QuestionType.SINGLE
MULTIPLE = QuestionType.MULTIPLE
JUDGE = QuestionType.JUDGE
FILL_BLANK = QuestionType.FILL_BLANK


# ---------------------------------------------------------------------------
# Required contract cases T-J01 .. T-J14 (docs/07-testing.md §3.1)
# ---------------------------------------------------------------------------

def test_T_J01_single_correct_answer():
    result = judge_answer(SINGLE, "A", "A")
    assert result.is_correct is True
    assert result.normalized_user_answer == "A"
    assert result.normalized_correct_answer == "A"
    assert result.answer_missing is False


def test_T_J02_single_wrong_answer():
    result = judge_answer(SINGLE, "A", "B")
    assert result.is_correct is False
    assert result.normalized_user_answer == "B"


@pytest.mark.parametrize("user_answer", ["C,A", "A,C"])
def test_T_J03_multiple_order_insensitive(user_answer):
    result = judge_answer(MULTIPLE, "A,C", user_answer)
    assert result.is_correct is True
    assert result.normalized_user_answer == "A,C"


def test_T_J04_multiple_missing_selection():
    assert judge_answer(MULTIPLE, "A,C", "A").is_correct is False


def test_T_J05_multiple_extra_selection():
    assert judge_answer(MULTIPLE, "A,C", "A,C,D").is_correct is False


def test_T_J06_multiple_duplicate_selection():
    result = judge_answer(MULTIPLE, "A,C", "A,A,C")
    assert result.is_correct is True
    assert result.normalized_user_answer == "A,C"


@pytest.mark.parametrize("user_answer", ["A；C", "A、C", "A/C", "A|C"])
def test_T_J07_multiple_mixed_separators(user_answer):
    assert judge_answer(MULTIPLE, "A,C", user_answer).is_correct is True


def test_T_J08_multiple_fullwidth_letters():
    assert judge_answer(MULTIPLE, "A,C", "Ａ,Ｃ").is_correct is True


@pytest.mark.parametrize("user_answer", ["true", "对", "正确", "是", "√", "T"])
def test_T_J09_judge_true_aliases(user_answer):
    result = judge_answer(JUDGE, "true", user_answer)
    assert result.is_correct is True
    assert result.normalized_user_answer == "true"


@pytest.mark.parametrize("user_answer", ["false", "错", "错误", "否", "×", "F"])
def test_T_J10_judge_false_aliases(user_answer):
    result = judge_answer(JUDGE, "false", user_answer)
    assert result.is_correct is True
    assert result.normalized_user_answer == "false"


@pytest.mark.parametrize(
    ("question_type", "correct_answer"),
    [(SINGLE, "A"), (MULTIPLE, "A,C"), (JUDGE, "true")],
)
def test_T_J11_empty_user_answer_is_wrong(question_type, correct_answer):
    result = judge_answer(question_type, correct_answer, "")
    assert result.is_correct is False
    assert result.answer_missing is False
    assert result.normalized_user_answer == ""


@pytest.mark.parametrize(
    ("question_type", "user_answer"),
    [(SINGLE, "A"), (MULTIPLE, "A,C"), (JUDGE, "true")],
)
def test_T_J12_empty_standard_answer(question_type, user_answer):
    result = judge_answer(question_type, "", user_answer)
    assert result.is_correct is False
    assert result.answer_missing is True
    assert result.normalized_correct_answer == ""


def test_T_J13_invalid_characters_is_wrong():
    result = judge_answer(SINGLE, "A", "??")
    assert result.is_correct is False
    assert result.normalized_user_answer == "??"


@pytest.mark.parametrize(
    "user_answer", ["  A  ", "\u3000A\u3000", " A \u3000", "\tA\t"]
)
def test_T_J14_surrounding_and_fullwidth_spaces(user_answer):
    assert judge_answer(SINGLE, "A", user_answer).is_correct is True


# ---------------------------------------------------------------------------
# Normalization order (docs/04-question-schema.md §4)
# ---------------------------------------------------------------------------

def test_normalize_single_strips_sorts_and_dedupes():
    # 全角逗号 → 半角, 去空白, 大写, 分隔符统一, 去重排序
    assert normalize_answer(" B，A ", SINGLE) == "A,B"


def test_normalize_multiple_collapses_consecutive_and_edge_commas():
    assert normalize_answer(",A,,B,", MULTIPLE) == "A,B"


def test_normalize_removes_internal_whitespace_including_fullwidth():
    # Step 2 deletes all whitespace (including \u3000); it is not a separator.
    assert normalize_answer("A \u3000 C", MULTIPLE) == "AC"


def test_normalize_judge_maps_true_aliases():
    assert normalize_answer("对", JUDGE) == "true"
    assert normalize_answer("TRUE", JUDGE) == "true"
    assert normalize_answer("√", JUDGE) == "true"


def test_normalize_judge_maps_false_aliases():
    assert normalize_answer("×", JUDGE) == "false"
    assert normalize_answer("FALSE", JUDGE) == "false"
    assert normalize_answer("错", JUDGE) == "false"


def test_normalize_judge_keeps_unknown_answer_uppercased():
    # Other judge inputs keep the step-3 (uppercased) result and are judged wrong.
    assert normalize_answer("maybe", JUDGE) == "MAYBE"


# ---------------------------------------------------------------------------
# Branch coverage: short-circuit edges of every handler and of judge_answer
# ---------------------------------------------------------------------------

def test_single_non_letter_standard_answer_is_wrong():
    # correct == user, but _SINGLE_ANSWER.fullmatch fails -> False
    assert judge_answer(SINGLE, "AA", "AA").is_correct is False


def test_multiple_non_letter_answer_is_wrong():
    # expected == selected, but _MULTIPLE_ANSWER.fullmatch fails -> False
    assert judge_answer(MULTIPLE, "1", "1").is_correct is False


def test_judge_wrong_answer_short_circuits():
    # correct != user -> short-circuit False
    assert judge_answer(JUDGE, "true", "false").is_correct is False


def test_judge_unknown_normalized_answer_is_wrong():
    # correct == user, but value not in _JUDGE_ALIASES.values() -> False
    assert judge_answer(JUDGE, "maybe", "maybe").is_correct is False


def test_judge_result_is_dataclass_instance():
    result = judge_answer(SINGLE, "A", "A")
    assert isinstance(result, JudgeResult)


# ---------------------------------------------------------------------------
# NFR-01 extensibility: type-dispatch table registration (restored cleanly)
# ---------------------------------------------------------------------------

def test_register_judge_handler_extensibility_and_restore():
    original = JUDGE_HANDLERS[SINGLE]
    try:
        register_judge_handler(
            SINGLE, lambda correct, user: correct == user and user == "Z"
        )
        assert judge_answer(SINGLE, "Z", "Z").is_correct is True
        assert judge_answer(SINGLE, "A", "A").is_correct is False
    finally:
        JUDGE_HANDLERS[SINGLE] = original

    # Default handler is restored for subsequent tests.
    assert judge_answer(SINGLE, "A", "A").is_correct is True


def test_judge_handlers_covers_all_supported_types():
    assert set(JUDGE_HANDLERS) == {
        SINGLE, MULTIPLE, JUDGE, FILL_BLANK, *SUBJECTIVE_TYPES,
    }


def test_fill_blank_synonyms_case_and_width_normalization():
    correct = [["北京", "北平"], ["中国"]]
    result = judge_answer(FILL_BLANK, correct, ["  北平  ", "中国"])
    assert result.is_correct is True
    assert result.blank_results == [True, True]


def test_fill_blank_wrong_blank_marks_overall_false():
    correct = [["A"], ["B"]]
    result = judge_answer(FILL_BLANK, correct, ["A", "C"])
    assert result.is_correct is False
    assert result.blank_results == [True, False]


def test_fill_blank_fullwidth_punctuation_synonym():
    correct = [["A；B", "A,B"]]
    result = judge_answer(FILL_BLANK, correct, ["a,b"])
    assert result.is_correct is True
    assert result.blank_results == [True]


def test_subjective_handler_returns_none_pending_service():
    result = judge_answer(QuestionType.SHORT_ANSWER, "参考答案", "用户作答")
    assert result.is_correct is None
    assert result.answer_missing is False
