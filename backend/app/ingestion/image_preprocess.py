"""Clean up page images before OCR."""

import cv2
import numpy as np
from PIL import Image, ImageOps

TARGET_DPI = 300
LOW_DPI = 200
SMALL_IMAGE_SIDE = 1600
MAX_UPSCALE = 3.0
MAX_UPSCALED_SIDE = 5000
DESKEW_LIMIT_DEGREES = 10.0
DESKEW_STEP_DEGREES = 0.5
DESKEW_SAMPLE_WIDTH = 800
BACKGROUND_SCALE = 0.25
BACKGROUND_DILATE = 7
BACKGROUND_BLUR = 21


def upscale_factor(width: int, height: int, dpi: float | None) -> float:
    """Scale factor for low-resolution input. DPI metadata wins; image size is the fallback."""
    long_side = max(width, height)
    if dpi and 1 < dpi < LOW_DPI and long_side < 2500:
        factor = TARGET_DPI / dpi
    elif long_side < SMALL_IMAGE_SIDE:
        factor = 2.0
    else:
        return 1.0
    return max(1.0, min(factor, MAX_UPSCALE, MAX_UPSCALED_SIDE / long_side))


def rotate(gray: np.ndarray, angle: float, interpolation: int = cv2.INTER_LINEAR) -> np.ndarray:
    height, width = gray.shape
    matrix = cv2.getRotationMatrix2D((width / 2, height / 2), angle, 1.0)
    border = 0 if interpolation == cv2.INTER_NEAREST else 255
    return cv2.warpAffine(gray, matrix, (width, height), flags=interpolation, borderValue=border)


def deskew_angle(gray: np.ndarray) -> float:
    """Return the correcting rotation that makes text rows sharpest (projection profile)."""
    scale = min(1.0, DESKEW_SAMPLE_WIDTH / gray.shape[1])
    sample = cv2.resize(gray, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    _, ink = cv2.threshold(sample, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    coverage = np.count_nonzero(ink) / ink.size
    if not 0.001 < coverage < 0.4:
        return 0.0

    def sharpness(angle: float) -> float:
        rows = rotate(ink, angle, cv2.INTER_NEAREST).sum(axis=1, dtype=np.float64)
        return float(np.sum(np.diff(rows) ** 2))

    angles = np.arange(
        -DESKEW_LIMIT_DEGREES, DESKEW_LIMIT_DEGREES + DESKEW_STEP_DEGREES, DESKEW_STEP_DEGREES
    )
    return float(max(angles, key=sharpness))


def flatten_background(gray: np.ndarray) -> np.ndarray:
    """Divide out uneven lighting (shadows, tinted paper) without amplifying noise.

    The background is estimated on a reduced copy by removing the dark strokes (dilation)
    and smoothing what remains.
    """
    small = cv2.resize(
        gray, None, fx=BACKGROUND_SCALE, fy=BACKGROUND_SCALE, interpolation=cv2.INTER_AREA
    )
    kernel = np.ones((BACKGROUND_DILATE, BACKGROUND_DILATE), np.uint8)
    background = cv2.medianBlur(cv2.dilate(small, kernel), BACKGROUND_BLUR)
    background = cv2.resize(background, (gray.shape[1], gray.shape[0]))
    return cv2.divide(gray, background, scale=255)


def preprocess(image: Image.Image, dpi: float | None = None) -> np.ndarray:
    """EXIF rotate, grayscale, upscale, denoise, even out the background and deskew."""
    upright = ImageOps.exif_transpose(image)
    gray = np.asarray(upright.convert("L"))
    factor = upscale_factor(gray.shape[1], gray.shape[0], dpi)
    if factor > 1.0:
        gray = cv2.resize(gray, None, fx=factor, fy=factor, interpolation=cv2.INTER_CUBIC)
    gray = flatten_background(cv2.medianBlur(gray, 3))
    angle = deskew_angle(gray)
    if abs(angle) >= DESKEW_STEP_DEGREES:
        gray = rotate(gray, angle)
    return gray
