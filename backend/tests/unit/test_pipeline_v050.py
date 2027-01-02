"""FR-02/04/05, NFR-01/03. Check dirty DOCX semantics before model fallback."""

from pathlib import Path

import pytest

from quizforge.ingestion.docx_parser import DocxParser
from quizforge.pipeline.cleaner import CleaningChain
from quizforge.pipeline.text import chunk, normalize_document


def test_mixed_table_reading_order_and_merged_cells(dirty_exam: Path) -> None:
    raw = DocxParser().parse(dirty_exam)
    assert raw.splitlines() == [
        "学院内部资料", "- 3 -", "单选题", "第１题：选择\u200b协\ufeff议\x7f", "的英文名称？",
        "Ａ、", "proto-", "col", "Ｂ、\u3000route", "学院内部资料", "第 3 页 共 15 页",
        "（２）选择蓝色？ | A. 红", "B. 蓝", "学院内部资料", "Page 2 of 10",
        "3、雪是___1___色。", "参考答案：", "3. 白", "1.A 2.B",
    ]


def test_clean_mixed_exam_without_losing_stems_options_or_answers(dirty_exam: Path) -> None:
    result = normalize_document(DocxParser().parse(dirty_exam))
    assert [item.text for item in result.fragments] == [
        "1. 选择协议的英文名称？\nA. protocol\nB. route\n答案：A",
        "2. 选择蓝色？ | A. 红\nB. 蓝\n答案：B",
        "3. 雪是____色。\n答案：白",
    ]
    assert result.report.to_dict() == {
        "removed_control_chars": 3, "stripped_header_footer_lines": 3,
        "stripped_page_number_lines": 3, "stitched_lines": 3,
        "detached_answers_merged": 3, "detached_answers_unmatched": 0,
    }


def test_inline_answer_heading_backfills_by_question_number() -> None:
    text = "1. 选红色？\nA. 红\nB. 蓝\n2. 选蓝色？\nA. 红\nB. 蓝\n参考答案：2.B 1.A"
    output = normalize_document(text)
    assert [item.text for item in output.fragments] == [
        "1. 选红色？\nA. 红\nB. 蓝\n答案：A", "2. 选蓝色？\nA. 红\nB. 蓝\n答案：B",
    ]
    assert output.report.detached_answers_merged == 2


def test_repeated_section_titles_and_short_options_survive_header_filter() -> None:
    lines = ["判断题", "A. 是", "B. 否", "水印", "系内资料"]
    context = CleaningChain().run("\n".join(lines * 3))
    assert [line.text for line in context.lines] == ["判断题", "A. 是", "B. 否"] * 3
    assert context.stripped_header_footer_lines == 6


def test_numeric_option_continuations_are_not_page_numbers() -> None:
    raw = "1. 二加二等于多少？\nA.\n4\nB.\n5\n答案：A"
    result = normalize_document(raw)
    assert result.canonical_text == "1. 二加二等于多少？\nA. 4\nB. 5\n答案：A"
    assert result.report.stripped_page_number_lines == 0


def test_repeated_full_width_watermark_respects_configured_repeat_threshold() -> None:
    watermark = "学院教学资料，仅供本课程使用，请勿传阅。" * 5
    raw = "\n".join(f"{watermark}\n{i}. 判断陈述{i}。\n答案：对" for i in range(1, 4))
    result = normalize_document(raw)
    assert result.report.stripped_header_footer_lines == 3
    assert watermark not in result.canonical_text


def test_stitch_identifier_without_changing_its_spelling() -> None:
    result = normalize_document("1. 函数 load_\nconfig 的作用？")
    assert result.canonical_text == "1. 函数 load_config 的作用？"
    assert result.report.stitched_lines == 1


def test_zero_overlap_packs_whole_questions_in_original_order() -> None:
    fragments = normalize_document("\n".join(f"{i}. 唯一题目{i}" for i in range(1, 9))).fragments
    chunks = chunk(fragments, 24, overlap=12)
    assert len(chunks) > 1
    assert [item for batch in chunks for item in batch] == fragments


@pytest.mark.parametrize("text", ["extraordinarily_long_identifier", "one two three four five six"])
def test_unnumbered_overflow_preserves_words_and_all_text(text: str) -> None:
    pieces = [item.text for batch in chunk(normalize_document(text).fragments, 8, 3) for item in batch]
    assert "".join(pieces) == text
    assert [word for piece in pieces for word in piece.split()] == text.split()
