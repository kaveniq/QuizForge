"""T-03 独立 QA：文本分块器单元测试。

覆盖 docs/07-testing.md §3.3 的全部必测用例 T-C01~T-C04 以及边界情况。
"""

import pytest

from quizforge.ingestion.chunker import chunk_text


# --------------------------------------------------------------------------- #
# T-C01：文本短于上限 -> 单块返回
# --------------------------------------------------------------------------- #
def test_t_c01_shorter_than_max_chars_returns_single_chunk() -> None:
    text = "这是一段远短于上限的文本"
    assert chunk_text(text, max_chars=100, overlap=10) == [text]


def test_t_c01_exactly_max_chars_returns_single_chunk() -> None:
    text = "a" * 50
    assert chunk_text(text, max_chars=50, overlap=10) == [text]


# --------------------------------------------------------------------------- #
# T-C02：在题号边界切分，切点落在题号前
# --------------------------------------------------------------------------- #
def test_t_c02_cut_before_question_number() -> None:
    text = "1. 问题一\nA. 选项\n2. 问题二\nB. 选项\n"
    chunks = chunk_text(text, max_chars=13, overlap=0)
    assert chunks == ["1. 问题一\nA. 选项\n", "2. 问题二\nB. 选项\n"]
    assert "2. 问题二" not in chunks[0]


@pytest.mark.parametrize("marker", ["1.", "第2题", "（3）", "4、"])
def test_t_c02_question_number_styles(marker: str) -> None:
    # 第二题使用不同的题号书写风格，第一块必须在题号边界处结束。
    text = f"题目甲\nA. 选项\n{marker} 题目乙\nB. 选项\n"
    boundary = text.index(marker)
    chunks = chunk_text(text, max_chars=boundary, overlap=0)
    assert chunks[0] == "题目甲\nA. 选项\n"
    assert marker not in chunks[0]
    assert chunks[1].startswith(marker)


# --------------------------------------------------------------------------- #
# T-C03：无题号边界 -> 按段落边界切，不切破段落
# --------------------------------------------------------------------------- #
def test_t_c03_cut_at_paragraph_boundary() -> None:
    paragraphs = ["甲乙丙丁戊己庚辛壬癸"] * 6  # 无数字、无题号，纯文本段落
    text = "\n".join(paragraphs)
    chunks = chunk_text(text, max_chars=25, overlap=0)
    assert len(chunks) > 1
    for chunk in chunks[:-1]:
        assert chunk.endswith("\n"), "非末尾块必须在段落边界（\\n）结束"
    # overlap=0 时各块首尾相接，拼回原文，证明没有任何段落被截断或丢失。
    assert "".join(chunks) == text


# --------------------------------------------------------------------------- #
# T-C04：相邻块重叠长度等于配置的 overlap
# --------------------------------------------------------------------------- #
def test_t_c04_adjacent_overlap_equals_configured_overlap() -> None:
    text = "ABCDEFGHIJKLMNOPQRSTUVWXYZ" * 4  # 104 个可区分的字符，无任何边界
    max_chars = 20
    overlap = 4
    chunks = chunk_text(text, max_chars=max_chars, overlap=overlap)
    assert len(chunks) > 1
    assert all(len(c) <= max_chars for c in chunks)
    for i in range(len(chunks) - 1):
        assert chunks[i][-overlap:] == chunks[i + 1][:overlap]


# --------------------------------------------------------------------------- #
# 边界情况
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("text", ["", "   ", "\n\n\n", "  \n\t  "])
def test_empty_or_whitespace_returns_empty(text: str) -> None:
    assert chunk_text(text, max_chars=100, overlap=10) == []


@pytest.mark.parametrize("max_chars", [0, -1, -100])
def test_invalid_max_chars_raises_value_error(max_chars: int) -> None:
    with pytest.raises(ValueError):
        chunk_text("任意文本", max_chars=max_chars, overlap=0)


@pytest.mark.parametrize("overlap", [-1, -10])
def test_negative_overlap_raises_value_error(overlap: int) -> None:
    with pytest.raises(ValueError):
        chunk_text("任意文本", max_chars=10, overlap=overlap)


@pytest.mark.parametrize("overlap", [10, 11])
def test_overlap_not_less_than_max_chars_raises_value_error(overlap: int) -> None:
    with pytest.raises(ValueError):
        chunk_text("任意文本", max_chars=10, overlap=overlap)


def test_single_giant_paragraph_makes_forward_progress() -> None:
    # 单段无任何题号/段落边界，且远超剩余预算，仍必须前进且不超上限。
    text = "甲" * 100
    chunks = chunk_text(text, max_chars=30, overlap=5)
    assert len(chunks) == 4
    assert all(len(c) <= 30 for c in chunks)
