"""Shared ingestion result types."""

from collections.abc import Iterator
from dataclasses import dataclass, field
from enum import StrEnum


class ExtractionMethod(StrEnum):
    PDF_TEXT = "pdf_text"
    OCR = "ocr"
    SHEET = "sheet"


@dataclass(frozen=True)
class PageText:
    page_no: int
    text: str
    method: ExtractionMethod
    sheet_name: str | None = None
    ocr_confidence: float | None = None


@dataclass
class IngestStream:
    """Pages are produced lazily so very large files are never held in memory at once."""

    total_pages: int
    pages: Iterator[PageText]
    warnings: list[str] = field(default_factory=list)
