from enum import Enum


class ErrorCode(str, Enum):
    INVALID_FILE_TYPE = "INVALID_FILE_TYPE"
    FILE_TOO_LARGE = "FILE_TOO_LARGE"
    INVALID_INPUT = "INVALID_INPUT"
    BANK_NOT_FOUND = "BANK_NOT_FOUND"
    DOCUMENT_NOT_FOUND = "DOCUMENT_NOT_FOUND"
    IMPORT_JOB_NOT_FOUND = "IMPORT_JOB_NOT_FOUND"
    QUESTION_NOT_FOUND = "QUESTION_NOT_FOUND"
    ISSUE_NOT_FOUND = "ISSUE_NOT_FOUND"
    DUPLICATE_BANK_NAME = "DUPLICATE_BANK_NAME"
    DUPLICATE_DOCUMENT = "DUPLICATE_DOCUMENT"
    QUESTION_VALIDATION_FAILED = "QUESTION_VALIDATION_FAILED"
    EXTRACTION_FAILED = "EXTRACTION_FAILED"
    LLM_UPSTREAM_ERROR = "LLM_UPSTREAM_ERROR"
    LLM_TIMEOUT = "LLM_TIMEOUT"
    INTERNAL_ERROR = "INTERNAL_ERROR"


ERROR_STATUS_CODES: dict[ErrorCode, int] = {
    ErrorCode.INVALID_FILE_TYPE: 400,
    ErrorCode.FILE_TOO_LARGE: 400,
    ErrorCode.INVALID_INPUT: 400,
    ErrorCode.BANK_NOT_FOUND: 404,
    ErrorCode.DOCUMENT_NOT_FOUND: 404,
    ErrorCode.IMPORT_JOB_NOT_FOUND: 404,
    ErrorCode.QUESTION_NOT_FOUND: 404,
    ErrorCode.ISSUE_NOT_FOUND: 404,
    ErrorCode.DUPLICATE_BANK_NAME: 409,
    ErrorCode.DUPLICATE_DOCUMENT: 409,
    ErrorCode.QUESTION_VALIDATION_FAILED: 422,
    ErrorCode.EXTRACTION_FAILED: 422,
    ErrorCode.LLM_UPSTREAM_ERROR: 502,
    ErrorCode.LLM_TIMEOUT: 504,
    ErrorCode.INTERNAL_ERROR: 500,
}


class QuizForgeError(Exception):
    def __init__(
        self,
        code: ErrorCode,
        message: str,
        detail: object = None,
        status_code: int | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.detail = detail
        self.status_code = ERROR_STATUS_CODES[code] if status_code is None else status_code
