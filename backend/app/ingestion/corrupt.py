"""Checks that apply to every file before a format-specific parser opens it."""

from pathlib import Path

from app.core.errors import ProcessingError, ReasonCode
from app.ingestion.filetype import HEAD_BYTES, FileKind, detect_kind


def precheck(path: Path, filename: str) -> FileKind:
    """Reject missing, empty and mislabelled files with a reason code."""
    if not path.is_file():
        raise ProcessingError(ReasonCode.FILE_MISSING, "The stored file could not be found.")
    if path.stat().st_size == 0:
        raise ProcessingError(ReasonCode.EMPTY_FILE, "The file is empty.")
    with path.open("rb") as handle:
        head = handle.read(HEAD_BYTES)
    return detect_kind(filename, head)
