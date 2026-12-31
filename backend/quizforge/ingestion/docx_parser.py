from collections.abc import Iterable, Iterator
from pathlib import Path
from zipfile import BadZipFile
from zlib import error as ZlibError

from docx import Document
from docx.opc.exceptions import PackageNotFoundError
from docx.oxml.exceptions import InvalidXmlError
from docx.table import Table, _Cell
from docx.text.paragraph import Paragraph

from quizforge.errors import ErrorCode, QuizForgeError
from quizforge.ingestion.base_parser import BaseParser


def _text_blocks(blocks: Iterable[Paragraph | Table]) -> Iterator[str]:
    for block in blocks:
        if isinstance(block, Paragraph):
            text = block.text
            if text.strip():
                yield text
            continue

        for row in block.rows:
            # Walk physical cells so a merged cell is visited only once.
            for cell_element in row._tr.tc_lst:
                cell = _Cell(cell_element, block)
                yield from _text_blocks(cell.iter_inner_content())


class DocxParser(BaseParser):
    supported_extensions = (".docx",)

    def parse(self, file_path: Path) -> str:
        if file_path.suffix.casefold() not in self.supported_extensions:
            raise QuizForgeError(ErrorCode.INVALID_FILE_TYPE, "文件必须为 .docx 格式")

        try:
            document = Document(str(file_path))
            return "\n".join(_text_blocks(document.iter_inner_content()))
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
