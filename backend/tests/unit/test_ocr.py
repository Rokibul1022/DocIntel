import numpy as np
import pytesseract
import pytest

from app.core.errors import ProcessingError, ReasonCode
from app.ingestion import ocr
from app.ingestion.router import ingest
from tests.fixtures.make_fixtures import INVOICE_LINES

# Character error rate ceilings on the synthetic fixtures. The actual values are printed
# with `pytest -s` so they can be reported from a real run.
MAX_CER = {
    "clean.png": 0.05,
    "clean.jpg": 0.05,
    "rotated.jpg": 0.05,
    "noisy.png": 0.05,
    "shadow.png": 0.05,
}


def words(*entries):
    """Build Tesseract-style output from (line, confidence, word) tuples."""
    return {
        "text": [word for _, _, word in entries],
        "conf": [conf for _, conf, _ in entries],
        "block_num": [1] * len(entries),
        "par_num": [1] * len(entries),
        "line_num": [line for line, _, _ in entries],
    }


def character_error_rate(reference: str, actual: str) -> float:
    """Levenshtein distance over whitespace-normalized text, divided by reference length."""
    reference, actual = " ".join(reference.split()), " ".join(actual.split())
    previous = list(range(len(actual) + 1))
    for i, expected in enumerate(reference, start=1):
        current = [i]
        for j, got in enumerate(actual, start=1):
            current.append(
                min(previous[j] + 1, current[-1] + 1, previous[j - 1] + (expected != got))
            )
        previous = current
    return previous[-1] / len(reference)


def test_assemble_rebuilds_lines_and_averages_confidence():
    result = ocr.assemble(words((1, 90, "Invoice"), (1, 80, "42"), (1, -1, ""), (2, 70, "Total")))

    assert result.text == "Invoice 42\nTotal"
    assert result.confidence == pytest.approx(80.0)


def test_assemble_with_no_words():
    assert ocr.assemble(words((1, -1, ""))) == ocr.OcrResult("", None)


def test_confident_result_is_not_retried(monkeypatch, settings):
    modes = []

    def fake(image, **kwargs):
        modes.append(kwargs["config"])
        return words((1, 95, "clear"))

    monkeypatch.setattr(pytesseract, "image_to_data", fake)

    assert ocr.run_ocr(np.zeros((5, 5)), settings).text == "clear"
    assert modes == ["--psm 6"]


def test_low_confidence_retries_and_keeps_the_better_result(monkeypatch, settings):
    outputs = {"--psm 6": words((1, 30, "blurry")), "--psm 4": words((1, 55, "better"))}
    monkeypatch.setattr(pytesseract, "image_to_data", lambda image, **kw: outputs[kw["config"]])

    result = ocr.run_ocr(np.zeros((5, 5)), settings)

    assert (result.text, result.confidence) == ("better", 55.0)


@pytest.mark.parametrize(
    "error", [pytesseract.TesseractNotFoundError(), RuntimeError("Tesseract process timeout")]
)
def test_engine_errors_become_processing_errors(monkeypatch, settings, error):
    def fail(image, **kwargs):
        raise error

    monkeypatch.setattr(pytesseract, "image_to_data", fail)

    with pytest.raises(ProcessingError) as caught:
        ocr.run_ocr(np.zeros((5, 5)), settings)
    assert caught.value.code == ReasonCode.OCR_FAILED


@pytest.mark.parametrize("name", list(MAX_CER))
def test_ocr_character_error_rate(fixture_files, settings, tesseract, name):
    (page,) = list(ingest(fixture_files[name], name, settings).pages)
    rate = character_error_rate("\n".join(INVOICE_LINES), page.text)

    print(f"{name}: CER={rate:.4f} confidence={page.ocr_confidence:.1f}")
    assert rate <= MAX_CER[name]


def test_blank_image_yields_no_text(fixture_files, settings, tesseract):
    (page,) = list(ingest(fixture_files["blank.png"], "blank.png", settings).pages)
    assert page.text == ""
