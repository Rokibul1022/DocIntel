import pytest

from app.core.errors import ProcessingError, ReasonCode
from app.ingestion import pdf as pdf_module
from app.ingestion.ocr import OcrResult
from app.ingestion.router import ingest
from app.ingestion.types import ExtractionMethod
from tests.fixtures.make_fixtures import digital_pdf


@pytest.fixture
def fake_ocr(monkeypatch):
    calls = []

    def run(image, settings):
        calls.append(image.shape)
        return OcrResult("text recovered from the scanned page by OCR", 88.0)

    monkeypatch.setattr(pdf_module, "run_ocr", run)
    return calls


def test_digital_pdf_uses_embedded_text(fixture_files, settings, fake_ocr):
    stream = ingest(fixture_files["digital.pdf"], "digital.pdf", settings)
    pages = list(stream.pages)

    assert stream.total_pages == 2
    assert [page.method for page in pages] == [ExtractionMethod.PDF_TEXT] * 2
    assert "INV-2041" in pages[0].text
    assert "Page marker 2" in pages[1].text
    assert fake_ocr == []


def test_mixed_pdf_only_ocrs_the_scanned_page(fixture_files, settings, fake_ocr):
    pages = list(ingest(fixture_files["mixed.pdf"], "mixed.pdf", settings).pages)

    assert [page.method for page in pages] == [ExtractionMethod.PDF_TEXT, ExtractionMethod.OCR]
    assert pages[1].ocr_confidence == 88.0
    assert len(fake_ocr) == 1


def test_scanned_page_is_rasterized_at_high_resolution(fixture_files, settings, fake_ocr):
    list(ingest(fixture_files["scanned.pdf"], "scanned.pdf", settings).pages)

    height, width = fake_ocr[0]
    assert width == pytest.approx(612 / 72 * 300, abs=2)
    assert height == pytest.approx(396 / 72 * 300, abs=2)


def test_pages_are_produced_lazily(tmp_path, settings, monkeypatch):
    path = tmp_path / "long.pdf"
    digital_pdf(path, pages=60)
    read = []
    original = pdf_module._read_page
    monkeypatch.setattr(
        pdf_module, "_read_page", lambda *args: read.append(args[1]) or original(*args)
    )

    stream = ingest(path, "long.pdf", settings)
    next(stream.pages)

    assert stream.total_pages == 60
    assert read == [1]
    assert len(list(stream.pages)) == 59


@pytest.mark.parametrize(
    ("name", "code"),
    [
        ("protected.pdf", ReasonCode.PASSWORD_PROTECTED),
        ("truncated.pdf", ReasonCode.CORRUPT_FILE),
        ("garbage.pdf", ReasonCode.CORRUPT_FILE),
        ("zero.pdf", ReasonCode.EMPTY_FILE),
        ("png_named.pdf", ReasonCode.UNSUPPORTED_TYPE),
    ],
)
def test_bad_pdfs_fail_with_reason(fixture_files, settings, name, code):
    with pytest.raises(ProcessingError) as caught:
        ingest(fixture_files[name], name, settings)
    assert caught.value.code == code


def test_page_limit(fixture_files, settings):
    limited = settings.model_copy(update={"max_pdf_pages": 1})
    with pytest.raises(ProcessingError) as caught:
        ingest(fixture_files["digital.pdf"], "digital.pdf", limited)
    assert caught.value.code == ReasonCode.PAGE_LIMIT_EXCEEDED


def test_scanned_pdf_with_real_ocr(fixture_files, settings, tesseract):
    (page,) = list(ingest(fixture_files["scanned.pdf"], "scanned.pdf", settings).pages)

    assert page.method == ExtractionMethod.OCR
    assert "INV-2041" in page.text
    assert page.ocr_confidence > settings.ocr_min_confidence
