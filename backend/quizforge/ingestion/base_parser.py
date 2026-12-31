from abc import ABC, abstractmethod
from pathlib import Path

from quizforge.errors import ErrorCode, QuizForgeError


class BaseParser(ABC):
    @property
    @abstractmethod
    def supported_extensions(self) -> tuple[str, ...]:
        """Return the filename suffixes accepted by this parser, including the leading dot."""

    @abstractmethod
    def parse(self, file_path: Path) -> str:
        """Extract plain text from a document."""


class ParserRegistry:
    def __init__(self) -> None:
        self._parsers: dict[str, BaseParser] = {}

    def register(self, parser: BaseParser) -> None:
        for extension in parser.supported_extensions:
            self._parsers[extension.casefold()] = parser

    def resolve(self, file_path: Path | str) -> BaseParser:
        """Resolve a parser from a path or a bare suffix such as '.docx'."""
        extension = (Path(file_path).suffix or str(file_path)).casefold()
        try:
            return self._parsers[extension]
        except KeyError:
            raise QuizForgeError(ErrorCode.INVALID_FILE_TYPE, "不支持的文件类型") from None
