import numpy as np
import pytest
from PIL import Image

from app.core.errors import ProcessingError, ReasonCode
from app.ingestion import image as image_module
from app.ingestion.image_preprocess import (
    deskew_angle,
    flatten_background,
    preprocess,
    upscale_factor,
)
from app.ingestion.ocr import OcrResult
from app.ingestion.router import ingest
from app.ingestion.types import ExtractionMethod
from tests.fixtures.make_fixtures import invoice_image


@pytest.fixture
def fake_ocr(monkeypatch):
    monkeypatch.setattr(image_module, "run_ocr", lambda image, settings: OcrResult("ok", 91.0))


@pytest.mark.parametrize("name", ["clean.png", "clean.jpg", "rotated.jpg", "noisy.png"])
def test_single_frame_images(fixture_files, settings, fake_ocr, name):
    stream = ingest(fixture_files[name], name, settings)
    (page,) = list(stream.pages)

    assert stream.total_pages == 1
    assert page.method == ExtractionMethod.OCR
    assert page.ocr_confidence == 91.0


def test_multi_frame_tiff_gives_one_page_per_frame(fixture_files, settings, fake_ocr):
    stream = ingest(fixture_files["multi.tiff"], "multi.tiff", settings)

    assert stream.total_pages == 3
    assert [page.page_no for page in stream.pages] == [1, 2, 3]


def test_truncated_image_is_corrupt(fixture_files, settings, fake_ocr):
    with pytest.raises(ProcessingError) as caught:
        list(ingest(fixture_files["truncated.png"], "truncated.png", settings).pages)
    assert caught.value.code == ReasonCode.CORRUPT_FILE


def test_pixel_limit(fixture_files, settings, fake_ocr):
    tight = settings.model_copy(update={"max_image_pixels": 1000})
    with pytest.raises(ProcessingError) as caught:
        list(ingest(fixture_files["clean.png"], "clean.png", tight).pages)
    assert caught.value.code == ReasonCode.FILE_TOO_LARGE


@pytest.mark.parametrize(
    ("width", "height", "dpi", "expected"),
    [
        (800, 600, None, 2.0),
        (850, 1100, 100.0, 3.0),
        (2400, 3300, 300.0, 1.0),
        (3000, 4000, None, 1.0),
    ],
)
def test_upscale_factor(width, height, dpi, expected):
    assert upscale_factor(width, height, dpi) == pytest.approx(expected)


@pytest.mark.parametrize("skew", [-5.0, -2.0, 3.0, 5.0])
def test_deskew_finds_the_correcting_angle(skew):
    tilted = np.asarray(invoice_image().rotate(skew, fillcolor=255))
    assert deskew_angle(tilted) == pytest.approx(-skew, abs=0.5)


def test_deskew_leaves_blank_page_alone():
    assert deskew_angle(np.full((300, 300), 255, dtype=np.uint8)) == 0.0


def test_preprocess_returns_upscaled_grayscale_image():
    result = preprocess(Image.new("RGB", (400, 300), "white"))

    assert result.shape == (600, 800)
    assert result.dtype == np.uint8


def test_flatten_background_removes_a_shadow_but_keeps_the_text():
    page = np.asarray(invoice_image(), dtype=np.float64)
    shaded = (page * np.linspace(0.35, 1.0, page.shape[1])).astype(np.uint8)

    flat = flatten_background(shaded)

    paper = page == 255
    assert np.percentile(flat[paper], 5) > 230
    assert np.median(flat[page == 0]) < 80
