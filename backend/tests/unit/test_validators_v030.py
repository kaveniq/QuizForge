"""v0.3.0 validator coverage: fill_blank, term_definition, short_answer (FR-04 / FR-06)."""

from __future__ import annotations

import pytest

from quizforge.domain.enums import QuestionType
from quizforge.domain.schemas import Option
from quizforge.domain.validators import validate_question


def codes(violations) -> list[str]:
    return [v.code for v in violations]


def test_fill_blank_single_blank_valid():
    assert validate_question({
        "type": "fill_blank",
        "stem": "首都是____。",
        "options": [],
        "answer": [["北京", "北平"]],
    }) == []


def test_fill_blank_multi_blank_valid():
    assert validate_question({
        "type": "fill_blank",
        "stem": "____和____是中国的邻邦。",
        "options": [],
        "answer": [["俄罗斯"], ["朝鲜"]],
    }) == []


def test_fill_blank_missing_placeholder_is_v9():
    violations = validate_question({
        "type": "fill_blank",
        "stem": "没有空位的题干",
        "options": [],
        "answer": [["A"]],
    })
    assert codes(violations) == ["V9"]


def test_fill_blank_blank_count_mismatch_is_v9():
    violations = validate_question({
        "type": "fill_blank",
        "stem": "一____二____",
        "options": [],
        "answer": [["A"]],
    })
    assert codes(violations) == ["V9"]


def test_fill_blank_nonempty_options_is_v9():
    violations = validate_question({
        "type": "fill_blank",
        "stem": "填____",
        "options": [{"key": "A", "text": "选项"}],
        "answer": [["x"]],
    })
    assert codes(violations) == ["V9"]


def test_term_definition_requires_nonempty_answer_empty_options():
    assert validate_question({
        "type": "term_definition",
        "stem": "什么叫协议？",
        "options": [],
        "answer": "网络通信规则",
    }) == []


def test_short_answer_key_points_optional():
    assert validate_question({
        "type": "short_answer",
        "stem": "简述三层架构。",
        "options": [],
        "answer": "表示层、业务层、数据层",
        "key_points": None,
    }) == []


def test_short_answer_options_must_be_empty():
    violations = validate_question({
        "type": "short_answer",
        "stem": "简答",
        "options": [Option(key="A", text="甲"), Option(key="B", text="乙")],
        "answer": "参考答案",
    })
    assert "V10" in codes(violations)


def test_objective_type_rejects_key_points():
    violations = validate_question({
        "type": "single",
        "stem": "题干？",
        "options": [{"key": "A", "text": "甲"}, {"key": "B", "text": "乙"}],
        "answer": "A",
        "key_points": ["不应出现"],
    })
    assert codes(violations) == ["V10"]


@pytest.mark.parametrize("qtype", ["fill_blank", "term_definition", "short_answer", "single", "multiple", "judge"])
def test_recover_payload_shapes_validate_when_minimal(qtype: str):
    payloads = {
        "fill_blank": {
            "type": "fill_blank",
            "stem": "填____",
            "options": [],
            "answer": [["答案"]],
            "analysis": "",
        },
        "term_definition": {
            "type": "term_definition",
            "stem": "术语",
            "options": [],
            "answer": "定义",
            "analysis": "",
        },
        "short_answer": {
            "type": "short_answer",
            "stem": "简答",
            "options": [],
            "answer": "要点",
            "analysis": "",
        },
        "single": {
            "type": "single",
            "stem": "单选？",
            "options": [{"key": "A", "text": "甲"}, {"key": "B", "text": "乙"}],
            "answer": "A",
            "analysis": "",
        },
        "multiple": {
            "type": "multiple",
            "stem": "多选？",
            "options": [
                {"key": "A", "text": "甲"},
                {"key": "B", "text": "乙"},
                {"key": "C", "text": "丙"},
            ],
            "answer": "A,C",
            "analysis": "",
        },
        "judge": {
            "type": "judge",
            "stem": "判断题。",
            "options": [],
            "answer": "true",
            "analysis": "",
        },
    }
    assert validate_question(payloads[qtype]) == []


def test_enum_count_is_six():
    assert len(QuestionType) == 6