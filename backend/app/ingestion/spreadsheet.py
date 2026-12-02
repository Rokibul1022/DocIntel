"""XLSX, XLS and CSV ingestion: all sheets, header detection, text rendering."""

import codecs
import csv
import io
import math
import re
import struct
import zipfile
from collections import Counter
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from datetime import date, datetime, time
from decimal import Decimal
from itertools import islice
from pathlib import Path
from xml.etree.ElementTree import ParseError

import chardet
import openpyxl
import pandas as pd
import xlrd
from openpyxl.utils.exceptions import InvalidFileException

from app.core.config import Settings
from app.core.errors import ProcessingError, ReasonCode
from app.ingestion.filetype import OLE_MAGIC, FileKind
from app.ingestion.types import ExtractionMethod, IngestStream, PageText

HEADER_SEARCH_ROWS = 25
HEADER_STRENGTH = 0.75
MAX_PAGE_CHARS = 50_000
MAX_COMPRESSION_RATIO = 200
CSV_DELIMITERS = (",", ";", "\t", "|")
CSV_SAMPLE_ROWS = 50
ENCODING_SAMPLE_BYTES = 100_000
ENCRYPTED_MARKER = "EncryptedPackage".encode("utf-16-le")
NUMERIC_CELL = re.compile(r"^[\s$€£¥₹৳(+\-]*\d[\d.,\s]*[%)]*$")
DATE_CELL = re.compile(r"^\d{1,4}[-/.]\d{1,2}[-/.]\d{1,4}")


@dataclass
class Sheet:
    name: str
    headers: list[str]
    rows: list[list[str]]
    preamble: list[list[str]] = field(default_factory=list)  # rows above the header row
    raw_headers: list[str] = field(default_factory=list)  # header cells as written

    def to_frame(self) -> pd.DataFrame:
        return pd.DataFrame(self.rows, columns=self.headers, dtype=object)


def _corrupt() -> ProcessingError:
    return ProcessingError(ReasonCode.CORRUPT_FILE, "The spreadsheet is damaged or unreadable.")


def _protected() -> ProcessingError:
    return ProcessingError(ReasonCode.PASSWORD_PROTECTED, "The workbook is password protected.")


def format_cell(value: object) -> str:
    """Render a cell as text without adding float artifacts or changing the value."""
    match value:
        case None:
            return ""
        case bool():
            return "TRUE" if value else "FALSE"
        case float():
            if math.isnan(value):
                return ""
            text = format(Decimal(repr(round(value, 10))), "f")
            return text.removesuffix(".0")
        case datetime():
            if value.time() == time.min:
                return value.date().isoformat()
            return value.isoformat(sep=" ")
        case date() | time():
            return value.isoformat()
        case _:
            return " ".join(str(value).split())


def _is_label(cell: str) -> bool:
    return bool(cell) and not NUMERIC_CELL.match(cell) and not DATE_CELL.match(cell)


def find_header_row(grid: list[list[str]]) -> int | None:
    """The first row that is clearly a table header.

    A candidate has text labels in at least half of the columns. Rows with far fewer labels
    than the best candidate are skipped, so a "label | value" block above a table is not
    mistaken for its header.
    """
    if not grid:
        return None
    needed = max(1, math.ceil(len(grid[0]) / 2))
    counts = [sum(_is_label(cell) for cell in row) for row in grid[:HEADER_SEARCH_ROWS]]
    best = max(counts)
    if best < needed:
        return None
    threshold = max(needed, math.ceil(best * HEADER_STRENGTH))
    return next(index for index, count in enumerate(counts) if count >= threshold)


def normalize_headers(cells: list[str]) -> list[str]:
    """Lower-case, trim and de-duplicate headers; name blank ones by position."""
    headers: list[str] = []
    seen: Counter[str] = Counter()
    for position, cell in enumerate(cells, start=1):
        name = " ".join(cell.lower().split()) or f"column_{position}"
        seen[name] += 1
        headers.append(name if seen[name] == 1 else f"{name}_{seen[name]}")
    return headers


def build_sheet(name: str, rows: list[list[str]]) -> Sheet | None:
    """Drop empty columns and split rows into preamble, header and data."""
    if not rows:
        return None
    width = max(len(row) for row in rows)
    padded = [row + [""] * (width - len(row)) for row in rows]
    keep = [col for col in range(width) if any(row[col] for row in padded)]
    grid = [[row[col] for col in keep] for row in padded]
    header_at = find_header_row(grid)
    if header_at is None:
        return Sheet(name, normalize_headers([""] * len(keep)), grid)
    return Sheet(
        name,
        normalize_headers(grid[header_at]),
        grid[header_at + 1 :],
        grid[:header_at],
        grid[header_at],
    )


def _collect(
    name: str, raw_rows: Iterable[Iterable[object]], limit: int, warnings: list[str]
) -> Sheet | None:
    """Format the non-empty rows of one sheet, applying the row cap."""
    formatted = ([format_cell(value) for value in row] for row in raw_rows)
    non_empty = (row for row in formatted if any(row))
    rows = list(islice(non_empty, limit + 1))
    if len(rows) > limit:
        rows = rows[:limit]
        warnings.append(f"rows_truncated: sheet '{name}' was cut off after {limit} rows")
    return build_sheet(name, rows)


def _check_zip(path: Path, settings: Settings) -> None:
    """Reject encrypted, broken and decompression-bomb workbooks before parsing."""
    with path.open("rb") as handle:
        if handle.read(len(OLE_MAGIC)) == OLE_MAGIC:
            raise _protected() if ENCRYPTED_MARKER in path.read_bytes() else _corrupt()
    try:
        with zipfile.ZipFile(path) as archive:
            expanded = sum(item.file_size for item in archive.infolist())
    except (zipfile.BadZipFile, OSError) as exc:
        raise _corrupt() from exc
    too_big = expanded > settings.max_uncompressed_mb * 1024 * 1024
    if too_big or expanded > path.stat().st_size * MAX_COMPRESSION_RATIO:
        raise ProcessingError(ReasonCode.FILE_TOO_LARGE, "The workbook expands to an unsafe size.")


def _read_xlsx(path: Path, settings: Settings, warnings: list[str]) -> list[Sheet | None]:
    _check_zip(path, settings)
    try:
        workbook = openpyxl.load_workbook(path, read_only=True, data_only=True)
        try:
            sheets = []
            for worksheet in workbook.worksheets:
                worksheet.reset_dimensions()  # do not trust the size recorded in the file
                rows = worksheet.iter_rows(values_only=True)
                sheets.append(_collect(worksheet.title, rows, settings.max_sheet_rows, warnings))
            return sheets
        finally:
            workbook.close()
    except (
        zipfile.BadZipFile,
        InvalidFileException,
        ParseError,
        KeyError,
        ValueError,
        TypeError,
        IndexError,
        OSError,
    ) as exc:
        raise _corrupt() from exc


def _xls_value(cell: xlrd.sheet.Cell, datemode: int) -> object:
    if cell.ctype == xlrd.XL_CELL_DATE:
        return xlrd.xldate_as_datetime(cell.value, datemode)
    if cell.ctype == xlrd.XL_CELL_BOOLEAN:
        return bool(cell.value)
    if cell.ctype == xlrd.XL_CELL_ERROR:
        return xlrd.error_text_from_code.get(cell.value, "#ERROR")
    return cell.value


def _read_xls(path: Path, settings: Settings, warnings: list[str]) -> list[Sheet | None]:
    try:
        with xlrd.open_workbook(path, logfile=io.StringIO()) as workbook:
            sheets = []
            for worksheet in workbook.sheets():
                rows = (
                    [_xls_value(cell, workbook.datemode) for cell in worksheet.row(index)]
                    for index in range(worksheet.nrows)
                )
                sheets.append(_collect(worksheet.name, rows, settings.max_sheet_rows, warnings))
            return sheets
    except xlrd.XLRDError as exc:
        raise (_protected() if "encrypted" in str(exc).lower() else _corrupt()) from exc
    except (
        xlrd.compdoc.CompDocError,
        struct.error,
        AssertionError,
        KeyError,
        ValueError,
        TypeError,
        IndexError,
        OSError,
    ) as exc:
        raise _corrupt() from exc


def decode_text(data: bytes) -> str:
    """Decode CSV bytes: byte-order mark first, then UTF-8, then detection."""
    if data.startswith((codecs.BOM_UTF32_LE, codecs.BOM_UTF32_BE)):
        first_choice = "utf-32"
    elif data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        first_choice = "utf-16"
    else:
        first_choice = "utf-8-sig"
    try:
        return data.decode(first_choice)
    except UnicodeDecodeError:
        pass
    detected = chardet.detect(data[:ENCODING_SAMPLE_BYTES])["encoding"]
    if detected:
        try:
            return data.decode(detected)
        except (UnicodeDecodeError, LookupError):
            pass
    raise ProcessingError(ReasonCode.CORRUPT_FILE, "The text encoding could not be determined.")


def sniff_delimiter(text: str) -> str:
    """Pick the delimiter that splits the first rows most consistently."""

    def score(delimiter: str) -> tuple[float, int]:
        reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter)
        widths = Counter(len(row) for row in islice(reader, CSV_SAMPLE_ROWS) if row)
        if not widths:
            return (0.0, 0)
        width, count = widths.most_common(1)[0]
        return (count / widths.total(), width) if width > 1 else (0.0, 0)

    scores = {delimiter: score(delimiter) for delimiter in CSV_DELIMITERS}
    best = max(scores, key=scores.__getitem__)
    return best if scores[best][1] > 1 else ","


def _read_csv(path: Path, settings: Settings, warnings: list[str]) -> list[Sheet | None]:
    text = decode_text(path.read_bytes())
    if "\x00" in text:
        raise _corrupt()
    try:
        reader = csv.reader(io.StringIO(text, newline=""), delimiter=sniff_delimiter(text))
        return [_collect("csv", reader, settings.max_sheet_rows, warnings)]
    except csv.Error as exc:
        raise _corrupt() from exc


READERS = {FileKind.XLSX: _read_xlsx, FileKind.XLS: _read_xls, FileKind.CSV: _read_csv}


def read_workbook(
    path: Path, kind: FileKind, settings: Settings, warnings: list[str] | None = None
) -> list[Sheet]:
    """Return every non-empty sheet. Warnings (such as truncation) go into `warnings`."""
    sheets = READERS[kind](path, settings, warnings if warnings is not None else [])
    return [sheet for sheet in sheets if sheet]


def row_line(cells: list[str]) -> str:
    """How a spreadsheet row appears in the stored page text."""
    return " | ".join(cells)


def _chunk_sheet(sheet: Sheet, rows_per_page: int) -> Iterator[str]:
    """Split a sheet into text blocks, repeating the header on every block."""
    header = row_line(sheet.headers)
    lines = [*(row_line(row) for row in sheet.preamble), header]
    size = sum(len(line) for line in lines)
    count = 0
    for row in sheet.rows:
        line = row_line(row)
        if count and (count >= rows_per_page or size + len(line) > MAX_PAGE_CHARS):
            yield "\n".join(lines)
            lines, size, count = [header], len(header), 0
        lines.append(line)
        size += len(line)
        count += 1
    yield "\n".join(lines)


def render_pages(sheets: list[Sheet], rows_per_page: int) -> list[PageText]:
    chunks = ((sheet.name, text) for sheet in sheets for text in _chunk_sheet(sheet, rows_per_page))
    return [
        PageText(number, text, ExtractionMethod.SHEET, sheet_name=name)
        for number, (name, text) in enumerate(chunks, start=1)
    ]


def ingest_spreadsheet(path: Path, kind: FileKind, settings: Settings) -> IngestStream:
    warnings: list[str] = []
    sheets = read_workbook(path, kind, settings, warnings)
    pages = render_pages(sheets, settings.sheet_rows_per_page)
    return IngestStream(len(pages), iter(pages), warnings)
