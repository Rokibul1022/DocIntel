"""JPG, PNG and (multi-frame) TIFF ingestion."""

from collections.abc import Iterator
from pathlib import Path

from PIL import Image, UnidentifiedImageError

from app.core.config import Settings
from app.core.errors import ProcessingError, ReasonCode
from app.ingestion.image_preprocess import preprocess
from app.ingestion.ocr import run_ocr
from app.ingestion.parallel import Job, in_page_order
from app.ingestion.types import ExtractionMethod, IngestStream, PageText

DECODE_ERRORS = (UnidentifiedImageError, OSError, SyntaxError, ValueError, EOFError)


def _corrupt() -> ProcessingError:
    return ProcessingError(ReasonCode.CORRUPT_FILE, "The image is damaged or truncated.")


def _too_large() -> ProcessingError:
    return ProcessingError(ReasonCode.FILE_TOO_LARGE, "The image has too many pixels.")


def _open(path: Path, settings: Settings) -> tuple[Image.Image, int]:
    try:
        image = Image.open(path)
        frames = getattr(image, "n_frames", 1)
    except Image.DecompressionBombError as exc:
        raise _too_large() from exc
    except DECODE_ERRORS as exc:
        raise _corrupt() from exc
    if frames > settings.max_pdf_pages:
        image.close()
        raise ProcessingError(ReasonCode.PAGE_LIMIT_EXCEEDED, "The image has too many frames.")
    return image, frames


def _load_frame(
    image: Image.Image, index: int, settings: Settings
) -> tuple[Image.Image, float | None]:
    try:
        image.seek(index)
        if image.width * image.height > settings.max_image_pixels:
            raise _too_large()
        image.load()
        dpi = image.info.get("dpi")
        return image.copy(), float(dpi[0]) if dpi else None
    except Image.DecompressionBombError as exc:
        raise _too_large() from exc
    except DECODE_ERRORS as exc:
        raise _corrupt() from exc


def _frames(image: Image.Image, frames: int, settings: Settings) -> Iterator[Job]:
    """Decode frames one at a time and return a job that reads each by OCR."""
    for index in range(frames):
        frame, dpi = _load_frame(image, index, settings)

        def recognise(frame=frame, dpi=dpi, page_no=index + 1) -> PageText:
            result = run_ocr(preprocess(frame, dpi), settings)
            return PageText(
                page_no=page_no,
                text=result.text,
                method=ExtractionMethod.OCR,
                ocr_confidence=result.confidence,
            )

        yield recognise


def _pages(image: Image.Image, frames: int, settings: Settings) -> Iterator[PageText]:
    with image:
        yield from in_page_order(_frames(image, frames, settings), settings.ocr_parallel_pages)


def ingest_image(path: Path, settings: Settings) -> IngestStream:
    image, frames = _open(path, settings)
    return IngestStream(total_pages=frames, pages=_pages(image, frames, settings))
