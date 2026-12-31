"""T-03 独立 QA：docx 解析器与解析器注册表单元测试。"""

from pathlib import Path

import pytest
from docx import Document

from quizforge.errors import ErrorCode, QuizForgeError
from quizforge.ingestion.base_parser import BaseParser, ParserRegistry
from quizforge.ingestion.docx_parser import DocxParser

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"


def test_fixture_sizes_within_budget() -> None:
    for name in ("simple_10_single", "mixed_types", "duplicate_questions"):
        assert (FIXTURES / f"{name}.docx").stat().st_size <= 100 * 1024


def test_simple_fixture_preserves_question_order() -> None:
    text = DocxParser().parse(FIXTURES / "simple_10_single.docx")
    positions = [text.index(f"{n}. ") for n in range(1, 11)]
    assert positions == sorted(positions)
    assert text.count("答案：") == 10
    assert "\n\n" not in text  # 空段落被丢弃


def test_mixed_fixture_keeps_paragraph_and_table_order() -> None:
    text = DocxParser().parse(FIXTURES / "mixed_types.docx")
    order = [
        "一、单选题",
        "1. 下列哪种是编译型语言？",
        "二、多选题",
        "答案：A,B,D",
        "3. 判断题：太阳从西边升起。",
        "答案：错",
        "解析：太阳从东边升起。",
        "备注：判断题无选项",
        "三、简答题",
        "4. 简述三次握手的过程。",
    ]
    positions = [text.index(item) for item in order]
    assert positions == sorted(positions)
    # 表格内容出现在其前后段落之间，而不是被追加到文末。
    assert text.index("答案：A,B,D") < text.index("3. 判断题") < text.index("三、简答题")


def test_duplicate_fixture_contains_repeated_stems() -> None:
    text = DocxParser().parse(FIXTURES / "duplicate_questions.docx")
    assert text.count("下列哪个是水果？") == 4


def test_merged_cell_is_read_once(tmp_path: Path) -> None:
    document = Document()
    table = document.add_table(rows=1, cols=2)
    merged = table.cell(0, 0).merge(table.cell(0, 1))
    merged.text = "合并单元格题干"
    path = tmp_path / "merged.docx"
    document.save(str(path))
    assert DocxParser().parse(path) == "合并单元格题干"


def test_nested_table_text_is_extracted(tmp_path: Path) -> None:
    document = Document()
    outer = document.add_table(rows=1, cols=1)
    cell = outer.cell(0, 0)
    cell.paragraphs[0].text = "外层"
    inner = cell.add_table(rows=1, cols=1)
    inner.cell(0, 0).text = "内层"
    path = tmp_path / "nested.docx"
    document.save(str(path))
    assert DocxParser().parse(path) == "外层\n内层"


def test_empty_document_returns_empty_string(tmp_path: Path) -> None:
    path = tmp_path / "empty.docx"
    Document().save(str(path))
    assert DocxParser().parse(path) == ""


def test_corrupt_docx_raises_invalid_file_type(tmp_path: Path) -> None:
    path = tmp_path / "corrupt.docx"
    path.write_bytes(b"this is definitely not a zip archive")
    with pytest.raises(QuizForgeError) as exc_info:
        DocxParser().parse(path)
    assert exc_info.value.code is ErrorCode.INVALID_FILE_TYPE
    assert exc_info.value.status_code == 400


def test_truncated_docx_raises_invalid_file_type(tmp_path: Path) -> None:
    path = tmp_path / "truncated.docx"
    path.write_bytes((FIXTURES / "simple_10_single.docx").read_bytes()[:200])
    with pytest.raises(QuizForgeError) as exc_info:
        DocxParser().parse(path)
    assert exc_info.value.code is ErrorCode.INVALID_FILE_TYPE


def test_missing_file_raises_invalid_file_type(tmp_path: Path) -> None:
    with pytest.raises(QuizForgeError) as exc_info:
        DocxParser().parse(tmp_path / "missing.docx")
    assert exc_info.value.code is ErrorCode.INVALID_FILE_TYPE


@pytest.mark.parametrize("name", ["notes.txt", "legacy.doc", "noext", "doc.pdf"])
def test_non_docx_extension_raises_invalid_file_type(tmp_path: Path, name: str) -> None:
    path = tmp_path / name
    path.write_bytes(b"x")
    with pytest.raises(QuizForgeError) as exc_info:
        DocxParser().parse(path)
    assert exc_info.value.code is ErrorCode.INVALID_FILE_TYPE


def test_uppercase_extension_is_accepted(tmp_path: Path) -> None:
    path = tmp_path / "UPPER.DOCX"
    document = Document()
    document.add_paragraph("大写扩展名")
    document.save(str(path))
    assert DocxParser().parse(path) == "大写扩展名"


class _TxtParser(BaseParser):
    supported_extensions = (".txt", ".TEXT")

    def parse(self, file_path: Path) -> str:
        return file_path.read_text(encoding="utf-8")


def test_registry_resolves_registered_parsers_case_insensitively() -> None:
    registry = ParserRegistry()
    docx_parser = DocxParser()
    txt_parser = _TxtParser()
    registry.register(docx_parser)
    registry.register(txt_parser)
    assert registry.resolve(Path("a/b/exam.DOCX")) is docx_parser
    assert registry.resolve("exam.docx") is docx_parser
    assert registry.resolve(".docx") is docx_parser
    assert registry.resolve(Path("x.txt")) is txt_parser
    assert registry.resolve(Path("x.text")) is txt_parser


def test_registry_extension_via_subclass_parses_content(tmp_path: Path) -> None:
    registry = ParserRegistry()
    registry.register(_TxtParser())
    path = tmp_path / "q.txt"
    path.write_text("1. 题干", encoding="utf-8")
    assert registry.resolve(path).parse(path) == "1. 题干"


def test_registry_unknown_extension_raises_invalid_file_type() -> None:
    registry = ParserRegistry()
    registry.register(DocxParser())
    with pytest.raises(QuizForgeError) as exc_info:
        registry.resolve(Path("x.pdf"))
    assert exc_info.value.code is ErrorCode.INVALID_FILE_TYPE


def test_registry_later_registration_overrides_earlier() -> None:
    registry = ParserRegistry()
    first, second = DocxParser(), DocxParser()
    registry.register(first)
    registry.register(second)
    assert registry.resolve("a.docx") is second


def test_base_parser_cannot_be_instantiated() -> None:
    with pytest.raises(TypeError):
        BaseParser()  # type: ignore[abstract]
