"""Tesseract OCR with a per-page mean confidence."""

from dataclasses import dataclass

import numpy as np
import pytesseract

from app.core.config import Settings
from app.core.errors import ProcessingError, ReasonCode

PRIMARY_PSM = 6
FALLBACK_PSM = 4


@dataclass(frozen=True)
class OcrResult:
    text: str
    confidence: float | None  # mean word confidence 0-100; None when no words were found


def assemble(data: dict[str, list]) -> OcrResult:
    """Rebuild lines from Tesseract word boxes and average the word confidences."""
    lines: dict[tuple[int, int, int], list[str]] = {}
    confidences: list[float] = []
    for index, word in enumerate(data["text"]):
        confidence = float(data["conf"][index])
        if confidence < 0 or not word.strip():
            continue
        key = (data["block_num"][index], data["par_num"][index], data["line_num"][index])
        lines.setdefault(key, []).append(word.strip())
        confidences.append(confidence)
    text = "\n".join(" ".join(words) for words in lines.values())
    mean = sum(confidences) / len(confidences) if confidences else None
    return OcrResult(text, mean)


def _recognize(image: np.ndarray, psm: int, settings: Settings) -> OcrResult:
    try:
        data = pytesseract.image_to_data(
            image,
            lang=settings.ocr_langs,
            config=f"--psm {psm}",
            output_type=pytesseract.Output.DICT,
            timeout=settings.ocr_timeout_seconds,
        )
    except pytesseract.TesseractNotFoundError as exc:
        raise ProcessingError(ReasonCode.OCR_FAILED, "The OCR engine is not installed.") from exc
    except RuntimeError as exc:  # TesseractError and pytesseract's timeout
        raise ProcessingError(ReasonCode.OCR_FAILED, "OCR failed or timed out.") from exc
    return assemble(data)


def run_ocr(image: np.ndarray, settings: Settings) -> OcrResult:
    """OCR the page; if confidence is low, try another segmentation mode and keep the best."""
    first = _recognize(image, PRIMARY_PSM, settings)
    if first.confidence is not None and first.confidence >= settings.ocr_min_confidence:
        return first
    second = _recognize(image, FALLBACK_PSM, settings)
    return max(first, second, key=lambda r: (r.confidence or -1.0, len(r.text)))
