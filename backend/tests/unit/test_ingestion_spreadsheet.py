from datetime import datetime

import pytest

from app.core.errors import ProcessingError, ReasonCode
from app.ingestion.filetype import FileKind
from app.ingestion.router import ingest
from app.ingestion.spreadsheet import (
    build_sheet,
    format_cell,
    normalize_headers,
    read_workbook,
    sniff_delimiter,
)
from app.ingestion.types import ExtractionMethod

EXPECTED_HEADERS = ["invoice no", "description", "quantity", "unit price", "amount"]


def test_xlsx_reads_all_sheets_and_skips_empty_ones(fixture_files, settings):
    sheets = read_workbook(fixture_files["invoice.xlsx"], FileKind.XLSX, settings)

    assert [sheet.name for sheet in sheets] == ["Invoice", "Totals"]
    invoice = sheets[0]
    assert invoice.headers == EXPECTED_HEADERS
    assert invoice.preamble == [["ACME SUPPLIES LTD - March statement", "", "", "", ""]]
    assert invoice.rows[1] == ["INV-2041", "Widget B", "2", "40.5", "81"]
    assert sheets[1].rows[-1] == ["Total", "199.1"]


def test_xlsx_pages_keep_merged_title_text(fixture_files, settings):
    stream = ingest(fixture_files["invoice.xlsx"], "invoice.xlsx", settings)
    pages = list(stream.pages)

    assert stream.total_pages == 2
    assert [page.sheet_name for page in pages] == ["Invoice", "Totals"]
    assert all(page.method == ExtractionMethod.SHEET for page in pages)
    assert "ACME SUPPLIES LTD - March statement" in pages[0].text
    assert "INV-2041 | Widget A | 4 | 25 | 100" in pages[0].text


def test_xls_reads_sheets_and_formats_dates(fixture_files, settings):
    sheets = read_workbook(fixture_files["legacy.xls"], FileKind.XLS, settings)

    assert [sheet.name for sheet in sheets] == ["Invoice", "Dates"]
    assert sheets[0].headers == EXPECTED_HEADERS
    assert sheets[1].rows == [["2026-03-14"]]


@pytest.mark.parametrize("name", ["utf8.csv", "utf16.csv"])
def test_csv_encodings_and_delimiters(fixture_files, settings, name):
    (sheet,) = read_workbook(fixture_files[name], FileKind.CSV, settings)

    assert sheet.headers == EXPECTED_HEADERS
    assert sheet.rows[0][:2] == ["INV-2041", "Widget A"]


def test_semicolon_csv_keeps_decimal_commas(fixture_files, settings):
    (sheet,) = read_workbook(fixture_files["semicolon.csv"], FileKind.CSV, settings)

    assert sheet.headers == ["invoice no", "description", "amount"]
    assert sheet.rows[0] == ["INV-7", "Café supplies", "12,50"]


def test_latin1_csv_is_decoded(tmp_path, settings):
    path = tmp_path / "latin.csv"
    rows = "Supplier,Ville,Total\n" + "Société Générale,Orléans à côté,10\n" * 20
    path.write_bytes(rows.encode("latin-1"))

    (sheet,) = read_workbook(path, FileKind.CSV, settings)

    assert len(sheet.rows) == 20
    assert sheet.rows[0][2] == "10"


def test_row_cap_is_reported(fixture_files, settings):
    capped = settings.model_copy(update={"max_sheet_rows": 2})
    stream = ingest(fixture_files["utf8.csv"], "utf8.csv", capped)

    assert any(warning.startswith("rows_truncated") for warning in stream.warnings)
    assert "Widget B" not in next(stream.pages).text


def test_long_sheet_is_split_into_pages_with_repeated_header(tmp_path, settings):
    path = tmp_path / "long.csv"
    path.write_text("Item,Amount\n" + "".join(f"item{i},{i}\n" for i in range(450)))

    pages = list(ingest(path, "long.csv", settings).pages)

    assert [page.page_no for page in pages] == [1, 2, 3]
    assert all(page.text.startswith("item | amount") for page in pages)
    assert "item449 | 449" in pages[-1].text


def test_empty_workbook_has_no_pages(fixture_files, settings):
    assert ingest(fixture_files["empty.xlsx"], "empty.xlsx", settings).total_pages == 0


@pytest.mark.parametrize(
    ("name", "code"),
    [
        ("garbage.xlsx", ReasonCode.CORRUPT_FILE),
        ("garbage.xls", ReasonCode.CORRUPT_FILE),
        ("binary.csv", ReasonCode.UNSUPPORTED_TYPE),
        ("protected.xlsx", ReasonCode.PASSWORD_PROTECTED),
    ],
)
def test_bad_spreadsheets_fail_with_reason(fixture_files, settings, name, code):
    with pytest.raises(ProcessingError) as caught:
        ingest(fixture_files[name], name, settings)
    assert caught.value.code == code


def test_decompression_bomb_is_rejected(fixture_files, settings):
    tight = settings.model_copy(update={"max_uncompressed_mb": 0})
    with pytest.raises(ProcessingError) as caught:
        ingest(fixture_files["invoice.xlsx"], "invoice.xlsx", tight)
    assert caught.value.code == ReasonCode.FILE_TOO_LARGE


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (None, ""),
        (float("nan"), ""),
        (0.1 + 0.2, "0.3"),
        (100.0, "100"),
        (1e-7, "0.0000001"),
        (1234567.89, "1234567.89"),
        (True, "TRUE"),
        (datetime(2026, 3, 14), "2026-03-14"),
        (datetime(2026, 3, 14, 9, 30), "2026-03-14 09:30:00"),
        ("  two\n lines ", "two lines"),
        ("007", "007"),
    ],
)
def test_format_cell(value, expected):
    assert format_cell(value) == expected


def test_headers_are_deduplicated_and_blank_ones_named():
    assert normalize_headers(["Amount", "amount", ""]) == ["amount", "amount_2", "column_3"]


def test_sheet_without_header_keeps_every_row():
    sheet = build_sheet("numbers", [["1", "2"], ["3", "4"]])
    assert sheet.headers == ["column_1", "column_2"]
    assert len(sheet.rows) == 2


@pytest.mark.parametrize("delimiter", [",", ";", "\t", "|"])
def test_sniff_delimiter(delimiter):
    text = delimiter.join(["a", "b", "c"]) + "\n" + delimiter.join(["1", "2", "3"]) + "\n"
    assert sniff_delimiter(text) == delimiter
