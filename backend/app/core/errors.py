"""Typed exceptions with reason codes."""

from enum import StrEnum
from typing import Any


class ReasonCode(StrEnum):
    CORRUPT_FILE = "CORRUPT_FILE"
    PASSWORD_PROTECTED = "PASSWORD_PROTECTED"
    UNSUPPORTED_TYPE = "UNSUPPORTED_TYPE"
    EMPTY_FILE = "EMPTY_FILE"
    NO_CONTENT = "NO_CONTENT"
    FILE_MISSING = "FILE_MISSING"
    FILE_TOO_LARGE = "FILE_TOO_LARGE"
    PAGE_LIMIT_EXCEEDED = "PAGE_LIMIT_EXCEEDED"
    OCR_FAILED = "OCR_FAILED"
    OCR_LOW_CONFIDENCE = "OCR_LOW_CONFIDENCE"
    LLM_INVALID_JSON = "LLM_INVALID_JSON"
    LLM_TIMEOUT = "LLM_TIMEOUT"
    LLM_RATE_LIMITED = "LLM_RATE_LIMITED"
    LLM_UNAVAILABLE = "LLM_UNAVAILABLE"
    LLM_AUTH_FAILED = "LLM_AUTH_FAILED"
    LLM_REQUEST_REJECTED = "LLM_REQUEST_REJECTED"
    TIME_LIMIT_EXCEEDED = "TIME_LIMIT_EXCEEDED"
    WORKER_CRASHED = "WORKER_CRASHED"
    DATABASE_UNAVAILABLE = "DATABASE_UNAVAILABLE"
    QUEUE_UNAVAILABLE = "QUEUE_UNAVAILABLE"
    INTERNAL_ERROR = "INTERNAL_ERROR"


class DocIntelError(Exception):
    """Base error. `message` must be safe to store and show: no document content."""

    def __init__(self, code: ReasonCode, message: str) -> None:
        super().__init__(code, message)
        self.code = code
        self.message = message

    def __str__(self) -> str:
        return f"{self.code}: {self.message}"


class ProcessingError(DocIntelError):
    """Permanent failure: retrying the same input will not help."""


class TransientError(DocIntelError):
    """Temporary failure: the task should be retried with backoff."""


class ApiError(Exception):
    """An error returned to API clients as {"error": {code, message, detail}}."""

    def __init__(self, status_code: int, code: str, message: str, detail: Any = None) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.detail = detail
