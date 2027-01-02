from collections.abc import Iterator
from pathlib import Path
from zipfile import BadZipFile
from zlib import error as ZlibError

from docx import Document
from docx.document import Document as DocumentObject
from docx.opc.exceptions import PackageNotFoundError
from docx.oxml.document import CT_Body
from docx.oxml.exceptions import InvalidXmlError
from docx.oxml.table import CT_Tbl, CT_Tc
from docx.oxml.text.paragraph import CT_P
from docx.table import Table, _Cell
from docx.text.paragraph import Paragraph

from quizforge.errors import ErrorCode, QuizForgeError
from quizforge.ingestion.base_parser import BaseParser

TABLE_CELL_SEPARATOR = " | "


def _is_vertical_merge_continuation(cell_element: CT_Tc) -> bool:
    """Return True for a non-leading cell in a vertically merged span."""
    tc_pr = cell_element.tcPr
    if tc_pr is None:
        return False
    v_merge = tc_pr.vMerge
    if v_merge is None:
        return False
    return v_merge.val != "restart"


def _extract_container(parent: DocumentObject | _Cell, container: CT_Body | CT_Tc) -> Iterator[str]:
    """Yield paragraphs and table rows in exact OOXML reading order."""
    for child in container.iterchildren():
        if isinstance(child, CT_P):
            text = Paragraph(child, parent).text
            if text.strip():
                yield text
        elif isinstance(child, CT_Tbl):
            yield from _extract_table(Table(child, parent))


def _extract_table(table: Table) -> Iterator[str]:
    """Extract table rows in order, deduplicating horizontal and vertical merged cells."""
    for row in table.rows:
        cells: list[str] = []
        # Walk physical <w:tc> elements so horizontally merged cells (gridSpan) are visited once.
        for cell_element in row._tr.tc_lst:
            if _is_vertical_merge_continuation(cell_element):
                continue
            cell = _Cell(cell_element, table)
            parts = list(_extract_container(cell, cell_element))
            if parts:
                cells.append("\n".join(parts))
        if cells:
            yield TABLE_CELL_SEPARATOR.join(cells)


class DocxParser(BaseParser):
    supported_extensions = (".docx",)

    def parse(self, file_path: Path) -> str:
        if file_path.suffix.casefold() not in self.supported_extensions:
            raise QuizForgeError(ErrorCode.INVALID_FILE_TYPE, "文件必须为 .docx 格式")

        try:
            document = Document(str(file_path))
            return "\n".join(_extract_container(document, document.element.body))
        except (
            AttributeError,
            BadZipFile,
            InvalidXmlError,
            KeyError,
            OSError,
            PackageNotFoundError,
            RuntimeError,
            SyntaxError,
            TypeError,
            ValueError,
            ZlibError,
        ):
            raise QuizForgeError(ErrorCode.INVALID_FILE_TYPE, "无法读取 .docx 文件") from None
