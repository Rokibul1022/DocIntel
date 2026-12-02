"""Generate small test files for every supported type and failure case.

All content is synthetic. Run directly to inspect the files:
    python backend/tests/fixtures/make_fixtures.py <output-dir>
"""

import io
import sys
from pathlib import Path

import numpy as np
import openpyxl
import pymupdf
import xlwt
from PIL import Image, ImageDraw, ImageFont
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

INVOICE_LINES = [
    "ACME SUPPLIES LTD",
    "Invoice Number: INV-2041",
    "Invoice Date: 2026-03-14",
    "Bill To: Northwind Traders",
    "Widget A      4     25.00     100.00",
    "Widget B      2     40.50      81.00",
    "Subtotal: 181.00",
    "Tax: 18.10",
    "Total: 199.10 USD",
]

TABLE_ROWS = [
    ["Invoice No", "Description", "Quantity", "Unit Price", "Amount"],
    ["INV-2041", "Widget A", 4, 25.0, 100.0],
    ["INV-2041", "Widget B", 2, 40.5, 81.0],
]

OLE_HEADER = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"


def invoice_image(lines: list[str] = INVOICE_LINES) -> Image.Image:
    image = Image.new("L", (1700, 1100), 255)
    draw = ImageDraw.Draw(image)
    font = ImageFont.load_default(size=44)
    for index, line in enumerate(lines):
        draw.text((90, 90 + index * 90), line, fill=0, font=font)
    return image


def noisy(image: Image.Image, seed: int = 7) -> Image.Image:
    rng = np.random.default_rng(seed)
    pixels = np.asarray(image, dtype=np.float64) + rng.normal(0, 22, (image.height, image.width))
    return Image.fromarray(np.clip(pixels, 0, 255).astype(np.uint8))


def shadowed(image: Image.Image) -> Image.Image:
    """Darken the left side, like a phone photo with a shadow across it."""
    ramp = np.linspace(0.35, 1.0, image.width)
    return Image.fromarray((np.asarray(image) * ramp).astype(np.uint8))


def text_pdf(path: Path, pages: list[list[str]]) -> None:
    """A digital PDF with the given lines on each page."""
    pdf = canvas.Canvas(str(path), pagesize=A4)
    for lines in pages:
        for index, line in enumerate(lines):
            pdf.drawString(60, 780 - index * 22, line)
        pdf.showPage()
    pdf.save()


def invoice_lines(
    number: str,
    *,
    supplier: str = "ACME SUPPLIES LTD",
    date: str = "2026-03-14",
    subtotal: str = "181.00",
    tax: str = "18.10",
    total: str = "199.10",
    items: tuple[str, ...] = (
        "Widget A      4     25.00     100.00",
        "Widget B      2     40.50      81.00",
    ),
) -> list[str]:
    return [
        supplier,
        f"Invoice Number: {number}",
        f"Invoice Date: {date}",
        "Bill To: Northwind Traders",
        *items,
        f"Subtotal: {subtotal}",
        f"Tax: {tax}",
        f"Total: {total} USD",
    ]


def digital_pdf(path: Path, pages: int = 2) -> None:
    pdf = canvas.Canvas(str(path), pagesize=A4)
    for number in range(1, pages + 1):
        for index, line in enumerate([*INVOICE_LINES, f"Page marker {number}"]):
            pdf.drawString(60, 780 - index * 22, line)
        pdf.showPage()
    pdf.save()


def image_pdf(path: Path, *, with_text_page: bool = False) -> None:
    """A scanned-style PDF; optionally with one digital page first (a mixed PDF)."""
    buffer = io.BytesIO()
    invoice_image().save(buffer, format="PNG")
    with pymupdf.open() as document:
        if with_text_page:
            page = document.new_page()
            page.insert_text((60, 80), "\n".join(INVOICE_LINES))
        page = document.new_page(width=612, height=396)
        page.insert_image(page.rect, stream=buffer.getvalue())
        document.save(path)


def protected_pdf(path: Path) -> None:
    with pymupdf.open() as document:
        document.new_page().insert_text((60, 80), "\n".join(INVOICE_LINES))
        document.save(
            path,
            encryption=pymupdf.PDF_ENCRYPT_AES_256,
            owner_pw="owner-secret",
            user_pw="user-secret",
        )


def xlsx_workbook(path: Path) -> None:
    workbook = openpyxl.Workbook()
    first = workbook.active
    first.title = "Invoice"
    first.append(["ACME SUPPLIES LTD - March statement"])
    first.merge_cells("A1:E1")
    first.append([])
    for row in TABLE_ROWS:
        first.append(row)
    second = workbook.create_sheet("Totals")
    second.append(["Label", "Value"])
    second.append(["Subtotal", 181.0])
    second.append(["Tax", 18.1])
    second.append(["Total", 199.1])
    workbook.create_sheet("Blank")
    workbook.save(path)


def empty_workbook(path: Path) -> None:
    workbook = openpyxl.Workbook()
    workbook.create_sheet("Also empty")
    workbook.save(path)


def xls_workbook(path: Path) -> None:
    workbook = xlwt.Workbook()
    sheet = workbook.add_sheet("Invoice")
    for row_index, row in enumerate(TABLE_ROWS):
        for column_index, value in enumerate(row):
            sheet.write(row_index, column_index, value)
    dates = workbook.add_sheet("Dates")
    dates.write(0, 0, "Invoice Date")
    dates.write(1, 0, 46095, xlwt.easyxf(num_format_str="YYYY-MM-DD"))  # 2026-03-14
    workbook.save(str(path))


def csv_text(delimiter: str) -> str:
    return "".join(delimiter.join(str(v) for v in row) + "\r\n" for row in TABLE_ROWS)


def make_all(directory: Path) -> dict[str, Path]:
    """Write every fixture into `directory` and return them by name."""
    directory.mkdir(parents=True, exist_ok=True)
    names = [
        "digital.pdf",
        "mixed.pdf",
        "scanned.pdf",
        "protected.pdf",
        "truncated.pdf",
        "zero.pdf",
        "garbage.pdf",
        "clean.png",
        "clean.jpg",
        "rotated.jpg",
        "noisy.png",
        "shadow.png",
        "multi.tiff",
        "blank.png",
        "truncated.png",
        "png_named.pdf",
        "invoice.xlsx",
        "empty.xlsx",
        "garbage.xlsx",
        "protected.xlsx",
        "legacy.xls",
        "garbage.xls",
        "utf8.csv",
        "utf16.csv",
        "semicolon.csv",
        "binary.csv",
    ]
    files = {name: directory / name for name in names}

    digital_pdf(files["digital.pdf"])
    image_pdf(files["mixed.pdf"], with_text_page=True)
    image_pdf(files["scanned.pdf"])
    protected_pdf(files["protected.pdf"])
    whole = files["digital.pdf"].read_bytes()
    files["truncated.pdf"].write_bytes(whole[: len(whole) // 3])
    files["zero.pdf"].write_bytes(b"")
    files["garbage.pdf"].write_bytes(b"%PDF-1.7\nthis is not really a pdf")

    clean = invoice_image()
    clean.save(files["clean.png"], dpi=(300, 300))
    clean.save(files["clean.jpg"], quality=92, dpi=(300, 300))
    clean.rotate(4, fillcolor=255, expand=True).save(files["rotated.jpg"], quality=90)
    noisy(clean).save(files["noisy.png"])
    shadowed(clean).save(files["shadow.png"])
    clean.save(
        files["multi.tiff"],
        save_all=True,
        append_images=[invoice_image(["Second page", "Total: 199.10"]), invoice_image(["Third"])],
    )
    Image.new("L", (800, 600), 255).save(files["blank.png"])
    png = files["clean.png"].read_bytes()
    files["truncated.png"].write_bytes(png[: len(png) // 2])
    files["png_named.pdf"].write_bytes(png)

    xlsx_workbook(files["invoice.xlsx"])
    empty_workbook(files["empty.xlsx"])
    files["garbage.xlsx"].write_bytes(b"PK\x03\x04" + b"broken" * 20)
    files["protected.xlsx"].write_bytes(
        OLE_HEADER + b"\x00" * 64 + "EncryptedPackage".encode("utf-16-le")
    )
    xls_workbook(files["legacy.xls"])
    files["garbage.xls"].write_bytes(OLE_HEADER + b"broken" * 20)

    files["utf8.csv"].write_bytes(csv_text(",").encode("utf-8"))
    files["utf16.csv"].write_bytes(csv_text("\t").encode("utf-16"))
    files["semicolon.csv"].write_bytes(
        "Invoice No;Description;Amount\r\nINV-7;Café supplies;12,50\r\nINV-7;Tea;3,00\r\n".encode()
    )
    files["binary.csv"].write_bytes(b"a,b\n1,\x00\x00\x00\n")
    return files


if __name__ == "__main__":
    for fixture in make_all(Path(sys.argv[1])).values():
        print(fixture)
