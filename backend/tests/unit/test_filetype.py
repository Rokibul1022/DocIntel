import pytest

from app.core.errors import ProcessingError, ReasonCode
from app.ingestion.corrupt import precheck
from app.ingestion.filetype import FileKind, detect_kind, extension_of


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("digital.pdf", FileKind.PDF),
        ("clean.png", FileKind.PNG),
        ("clean.jpg", FileKind.JPG),
        ("multi.tiff", FileKind.TIFF),
        ("invoice.xlsx", FileKind.XLSX),
        ("legacy.xls", FileKind.XLS),
        ("utf8.csv", FileKind.CSV),
        ("utf16.csv", FileKind.CSV),
        ("protected.xlsx", FileKind.XLSX),
    ],
)
def test_detects_supported_types(fixture_files, name, expected):
    assert precheck(fixture_files[name], name) == expected


@pytest.mark.parametrize(
    ("filename", "head"),
    [
        ("invoice.pdf", b"\x89PNG\r\n\x1a\n"),
        ("photo.png", b"\xff\xd8\xff\xe0"),
        ("data.csv", b"%PDF-1.7"),
        ("data.csv", b"abc\x00def"),
        ("book.xls", b"PK\x03\x04"),
    ],
)
def test_rejects_content_that_does_not_match_extension(filename, head):
    with pytest.raises(ProcessingError) as caught:
        detect_kind(filename, head)
    assert caught.value.code == ReasonCode.UNSUPPORTED_TYPE


@pytest.mark.parametrize("filename", ["run.exe", "notes.txt", "archive.zip", "no_extension"])
def test_rejects_unsupported_extensions(filename):
    with pytest.raises(ProcessingError) as caught:
        detect_kind(filename, b"hello")
    assert caught.value.code == ReasonCode.UNSUPPORTED_TYPE


def test_extension_is_case_insensitive_and_ignores_directories():
    assert extension_of(r"C:\temp\INVOICE.PDF") == ".pdf"


@pytest.mark.parametrize(
    ("name", "code"),
    [
        ("zero.pdf", ReasonCode.EMPTY_FILE),
        ("png_named.pdf", ReasonCode.UNSUPPORTED_TYPE),
    ],
)
def test_precheck_failures(fixture_files, name, code):
    with pytest.raises(ProcessingError) as caught:
        precheck(fixture_files[name], name)
    assert caught.value.code == code


def test_precheck_missing_file(tmp_path):
    with pytest.raises(ProcessingError) as caught:
        precheck(tmp_path / "gone.pdf", "gone.pdf")
    assert caught.value.code == ReasonCode.FILE_MISSING
