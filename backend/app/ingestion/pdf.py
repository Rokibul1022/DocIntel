"""PDF ingestion: digital text where present, OCR for pages with little text."""

from collections.abc import Iterator
from pathlib import Path

import pymupdf
from PIL import Image

from app.core.config import Settings
from app.core.errors import ProcessingError, ReasonCode
from app.ingestion.image_preprocess import preprocess
from app.ingestion.ocr import run_ocr
from app.ingestion.parallel import Job, in_page_order
from app.ingestion.types import ExtractionMethod, IngestStream, PageText

POINTS_PER_INCH = 72
CACHE_SHRINK_INTERVAL = 50
EOF_SEARCH_BYTES = 2048
READ_ERRORS = (pymupdf.FileDataError, pymupdf.mupdf.FzErrorBase, RuntimeError, ValueError)

pymupdf.TOOLS.mupdf_display_errors(False)


def _corrupt(message: str = "The PDF is damaged or truncated.") -> ProcessingError:
    return ProcessingError(ReasonCode.CORRUPT_FILE, message)


def _has_end_marker(path: Path) -> bool:
    with path.open("rb") as handle:
        handle.seek(max(0, path.stat().st_size - EOF_SEARCH_BYTES))
        return b"%%EOF" in handle.read()


def _check(document: pymupdf.Document, path: Path, settings: Settings) -> list[str]:
    """Reject unusable documents; return warnings for recoverable problems."""
    if document.needs_pass:
        raise ProcessingError(ReasonCode.PASSWORD_PROTECTED, "The PDF is password protected.")
    if document.page_count == 0:
        raise _corrupt()
    if document.page_count > settings.max_pdf_pages:
        raise ProcessingError(
            ReasonCode.PAGE_LIMIT_EXCEEDED,
            f"The PDF has more than {settings.max_pdf_pages} pages.",
        )
    if not document.is_repaired:
        return []
    # A repaired file with no end marker was cut off, so pages may be silently missing.
    if not _has_end_marker(path):
        raise _corrupt()
    return ["pdf_repaired: the file structure was damaged and had to be repaired"]


def _rasterize(page: pymupdf.Page, settings: Settings) -> tuple[Image.Image, float]:
    """Render a page to grayscale, lowering the DPI if the page is physically huge."""
    zoom = settings.ocr_dpi / POINTS_PER_INCH
    pixels = page.rect.width * page.rect.height * zoom * zoom
    if pixels > settings.max_image_pixels:
        zoom *= (settings.max_image_pixels / pixels) ** 0.5
    pixmap = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), colorspace=pymupdf.csGRAY)
    image = Image.frombytes(
        "L", (pixmap.width, pixmap.height), pixmap.samples, "raw", "L", pixmap.stride
    )
    return image, zoom * POINTS_PER_INCH


def _read_page(page: pymupdf.Page, page_no: int, settings: Settings) -> PageText | Job:
    """The page's digital text, or a job that reads a picture of the page by OCR.

    The page is rendered here because the PDF library must stay on one thread.
    """
    digital = page.get_text("text", sort=True).strip()
    if len(digital) >= settings.pdf_min_text_chars:
        return PageText(page_no, digital, ExtractionMethod.PDF_TEXT)
    image, dpi = _rasterize(page, settings)

    def recognise() -> PageText:
        result = run_ocr(preprocess(image, dpi), settings)
        if len(result.text.strip()) <= len(digital):
            return PageText(page_no, digital, ExtractionMethod.PDF_TEXT)
        return PageText(
            page_no, result.text, ExtractionMethod.OCR, ocr_confidence=result.confidence
        )

    return recognise


def _raw_pages(document: pymupdf.Document, settings: Settings) -> Iterator[PageText | Job]:
    for index in range(document.page_count):
        try:
            page = _read_page(document.load_page(index), index + 1, settings)
        except ProcessingError:
            raise
        except READ_ERRORS as exc:
            raise _corrupt(f"Page {index + 1} of the PDF could not be read.") from exc
        yield page
        if (index + 1) % CACHE_SHRINK_INTERVAL == 0:
            pymupdf.TOOLS.store_shrink(100)


def _pages(document: pymupdf.Document, settings: Settings) -> Iterator[PageText]:
    with document:
        yield from in_page_order(_raw_pages(document, settings), settings.ocr_parallel_pages)


def ingest_pdf(path: Path, settings: Settings) -> IngestStream:
    try:
        document = pymupdf.open(path, filetype="pdf")
    except READ_ERRORS as exc:
        raise _corrupt() from exc
    try:
        warnings = _check(document, path, settings)
    except ProcessingError:
        document.close()
        raise
    return IngestStream(document.page_count, _pages(document, settings), warnings)
