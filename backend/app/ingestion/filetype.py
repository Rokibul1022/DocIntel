"""Identify file types from the extension and confirm them with magic bytes."""

from enum import StrEnum
from pathlib import PurePosixPath

from app.core.errors import ProcessingError, ReasonCode

HEAD_BYTES = 8192


class FileKind(StrEnum):
    PDF = "pdf"
    JPG = "jpg"
    PNG = "png"
    TIFF = "tiff"
    XLSX = "xlsx"
    XLS = "xls"
    CSV = "csv"


EXTENSIONS: dict[str, FileKind] = {
    ".pdf": FileKind.PDF,
    ".jpg": FileKind.JPG,
    ".jpeg": FileKind.JPG,
    ".png": FileKind.PNG,
    ".tif": FileKind.TIFF,
    ".tiff": FileKind.TIFF,
    ".xlsx": FileKind.XLSX,
    ".xls": FileKind.XLS,
    ".csv": FileKind.CSV,
}

MIME_TYPES: dict[FileKind, str] = {
    FileKind.PDF: "application/pdf",
    FileKind.JPG: "image/jpeg",
    FileKind.PNG: "image/png",
    FileKind.TIFF: "image/tiff",
    FileKind.XLSX: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    FileKind.XLS: "application/vnd.ms-excel",
    FileKind.CSV: "text/csv",
}

JPG_MAGIC = b"\xff\xd8\xff"
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
TIFF_MAGICS = (b"II*\x00", b"MM\x00*", b"II+\x00", b"MM\x00+")
ZIP_MAGIC = b"PK\x03\x04"
OLE_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
UNICODE_BOMS = (b"\xff\xfe", b"\xfe\xff", b"\x00\x00\xfe\xff")
BINARY_MAGICS = (b"%PDF-", JPG_MAGIC, PNG_MAGIC, *TIFF_MAGICS, ZIP_MAGIC, OLE_MAGIC)


def extension_of(filename: str) -> str:
    return PurePosixPath(filename.replace("\\", "/")).suffix.lower()


def kind_from_filename(filename: str) -> FileKind:
    kind = EXTENSIONS.get(extension_of(filename))
    if kind is None:
        raise ProcessingError(ReasonCode.UNSUPPORTED_TYPE, "File extension is not supported.")
    return kind


def _is_text(head: bytes) -> bool:
    if head.startswith(UNICODE_BOMS):
        return True
    return b"\x00" not in head and not head.startswith(BINARY_MAGICS)


def matches_magic(kind: FileKind, head: bytes) -> bool:
    match kind:
        case FileKind.PDF:
            return b"%PDF-" in head[:1024]
        case FileKind.JPG:
            return head.startswith(JPG_MAGIC)
        case FileKind.PNG:
            return head.startswith(PNG_MAGIC)
        case FileKind.TIFF:
            return head.startswith(TIFF_MAGICS)
        case FileKind.XLSX:
            # A password-protected .xlsx is an OLE container; the reader reports it as such.
            return head.startswith((ZIP_MAGIC, OLE_MAGIC))
        case FileKind.XLS:
            return head.startswith(OLE_MAGIC)
        case FileKind.CSV:
            return _is_text(head)


def detect_kind(filename: str, head: bytes) -> FileKind:
    """Return the file kind, or raise if the content does not match the extension.

    An empty file passes here so the worker can record it as EMPTY_FILE.
    """
    kind = kind_from_filename(filename)
    if head and not matches_magic(kind, head):
        raise ProcessingError(
            ReasonCode.UNSUPPORTED_TYPE, f"File content does not match the .{kind} extension."
        )
    return kind
