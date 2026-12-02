"""Generate a labelled set of synthetic invoices with injected defects and corrupt files.

    python eval/generate_dataset.py --n 80 --seed 42
    python eval/generate_dataset.py --large-pdf              # 1000 pages, many invoices

The same seed gives the same ground truth. All companies and amounts are fictional.
"""

import argparse
import csv
import io
import json
import shutil
from dataclasses import asdict, dataclass, field
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from random import Random

import numpy as np
import openpyxl
import pymupdf
import xlwt
from PIL import Image, ImageDraw, ImageFilter, ImageFont
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

DEFAULT_OUT = Path(__file__).resolve().parent / "dataset"
CENT = Decimal("0.01")
ITEMS_PER_PAGE = 24
SUPPLIERS = (
    "Blue Harbor Trading Ltd",
    "Meghna Office Supplies Ltd",
    "Kestrel Industrial GmbH",
    "Juniper Software Inc",
    "Padma Logistics Ltd",
    "Orchard Furniture Inc",
    "Copperfield Print Works Ltd",
    "Nimbus Network Services GmbH",
)
CUSTOMERS = (
    "Northwind Traders",
    "Contoso Retail",
    "Sundarban Foods",
    "Ridgeway Clinic",
    "Harbour View Hotel",
    "Lantern Education Trust",
)
PRODUCTS = (
    "A4 copier paper",
    "Laser toner cartridge",
    "Ergonomic office chair",
    "Standing desk",
    "Network switch 24 port",
    "Annual support licence",
    "Freight handling",
    "Wireless keyboard",
    "LED monitor 27 inch",
    "Packaging film roll",
    "Safety helmet",
    "Cloud backup subscription",
    "Whiteboard markers",
    "Filing cabinet",
    "On-site installation",
)
CURRENCIES = ("USD", "EUR", "GBP", "BDT")
TAX_RATES = ("0", "0.05", "0.075", "0.10", "0.15", "0.20")
IMAGE_STYLES = ("png_clean", "jpg_noisy", "jpg_rotated", "png_lowres")
FORMATS = ("pdf", "scanned_pdf", *IMAGE_STYLES, "tiff", "xlsx", "csv", "xls")


@dataclass
class Item:
    description: str
    quantity: Decimal
    unit_price: Decimal
    amount: Decimal


@dataclass
class Invoice:
    invoice_number: str | None
    invoice_date: date | None
    supplier_name: str
    customer_name: str
    subtotal: Decimal
    tax: Decimal
    total: Decimal
    currency: str
    line_items: list[Item] = field(default_factory=list)


def money(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


class Factory:
    def __init__(self, seed: int) -> None:
        self.random = Random(seed)
        self.noise = np.random.default_rng(seed)
        self.sequence = 0

    def invoice(self, items: int | None = None) -> Invoice:
        self.sequence += 1
        count = items or self.random.choice((1, 2, 3, 4, 5, 6, 8, 12, self.random.randint(13, 25)))
        lines = []
        for _ in range(count):
            quantity = Decimal(self.random.randint(1, 20))
            price = money(Decimal(self.random.randint(150, 90000)) / 100)
            lines.append(
                Item(self.random.choice(PRODUCTS), quantity, price, money(quantity * price))
            )
        subtotal = sum((line.amount for line in lines), Decimal(0))
        tax = money(subtotal * Decimal(self.random.choice(TAX_RATES)))
        supplier = self.random.choice(SUPPLIERS)
        prefix = "".join(word[0] for word in supplier.split()[:3]).upper()
        return Invoice(
            invoice_number=f"{prefix}-26{self.sequence:05d}",
            invoice_date=date(2026, 1, 1) + timedelta(days=self.random.randint(0, 270)),
            supplier_name=supplier,
            customer_name=self.random.choice(CUSTOMERS),
            subtotal=subtotal,
            tax=tax,
            total=subtotal + tax,
            currency=self.random.choice(CURRENCIES),
            line_items=lines,
        )


# ---------------------------------------------------------------- rendering


def _draw_invoice(pdf: canvas.Canvas, invoice: Invoice) -> None:
    """Draw one invoice, continuing on further pages when the table is long."""
    pages = [
        invoice.line_items[start : start + ITEMS_PER_PAGE]
        for start in range(0, max(len(invoice.line_items), 1), ITEMS_PER_PAGE)
    ]
    for number, items in enumerate(pages, start=1):
        y = 790
        pdf.setFont("Helvetica-Bold", 16)
        pdf.drawString(50, y, invoice.supplier_name)
        pdf.setFont("Helvetica", 11)
        pdf.drawRightString(545, y, f"INVOICE   Page {number} of {len(pages)}")
        y -= 34
        if invoice.invoice_number:
            pdf.drawString(50, y, f"Invoice Number: {invoice.invoice_number}")
        y -= 18
        if invoice.invoice_date:
            pdf.drawString(50, y, f"Invoice Date: {invoice.invoice_date.isoformat()}")
        y -= 18
        pdf.drawString(50, y, f"Bill To: {invoice.customer_name}")
        y -= 34
        pdf.setFont("Helvetica-Bold", 10)
        pdf.drawString(50, y, "Description")
        for x, title in ((340, "Quantity"), (440, "Unit Price"), (545, "Amount")):
            pdf.drawRightString(x, y, title)
        pdf.line(50, y - 5, 545, y - 5)
        pdf.setFont("Helvetica", 10)
        for item in items:
            y -= 19
            pdf.drawString(50, y, item.description)
            pdf.drawRightString(340, y, f"{item.quantity}")
            pdf.drawRightString(440, y, f"{item.unit_price:,.2f}")
            pdf.drawRightString(545, y, f"{item.amount:,.2f}")
        if number == len(pages):
            y -= 30
            pdf.setFont("Helvetica", 11)
            for label, value in (
                ("Subtotal", invoice.subtotal),
                ("Tax", invoice.tax),
                ("Total", invoice.total),
            ):
                pdf.drawRightString(440, y, f"{label}:")
                pdf.drawRightString(545, y, f"{value:,.2f} {invoice.currency}")
                y -= 19
        pdf.showPage()


def write_pdf(path: Path, invoices: list[Invoice]) -> None:
    pdf = canvas.Canvas(str(path), pagesize=A4, invariant=1)
    for invoice in invoices:
        _draw_invoice(pdf, invoice)
    pdf.save()


def render_pages(invoice: Invoice, dpi: int) -> list[Image.Image]:
    buffer = io.BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=A4, invariant=1)
    _draw_invoice(pdf, invoice)
    pdf.save()
    with pymupdf.open(stream=buffer.getvalue(), filetype="pdf") as document:
        images = []
        for page in document:
            pixmap = page.get_pixmap(dpi=dpi, colorspace=pymupdf.csGRAY)
            images.append(Image.frombytes("L", (pixmap.width, pixmap.height), pixmap.samples))
    return images


def stack(images: list[Image.Image]) -> Image.Image:
    """Join the pages of a long invoice into one tall picture."""
    sheet = Image.new("L", (images[0].width, sum(image.height for image in images)), 255)
    top = 0
    for image in images:
        sheet.paste(image, (0, top))
        top += image.height
    return sheet


def degrade(image: Image.Image, factory: Factory, sigma: float, angle: float, blur: float):
    if angle:
        image = image.rotate(angle, resample=Image.Resampling.BICUBIC, fillcolor=255)
    if blur:
        image = image.filter(ImageFilter.GaussianBlur(blur))
    if sigma:
        pixels = np.asarray(image, dtype=np.float64)
        pixels = pixels + factory.noise.normal(0, sigma, pixels.shape)
        image = Image.fromarray(np.clip(pixels, 0, 255).astype(np.uint8))
    return image


def write_image(path: Path, invoice: Invoice, style: str, factory: Factory) -> None:
    dpi = 100 if style == "png_lowres" else 200
    image = stack(render_pages(invoice, dpi))
    if style == "jpg_noisy":
        image = degrade(image, factory, factory.random.uniform(12, 25), 0, 0.6)
    elif style == "jpg_rotated":
        angle = factory.random.choice((-1, 1)) * factory.random.uniform(1.5, 5)
        image = degrade(image, factory, 4, angle, 0)
    if path.suffix == ".jpg":
        image.save(path, quality=85, dpi=(dpi, dpi))
    else:
        image.save(path, dpi=(dpi, dpi))


def write_scanned_pdf(path: Path, invoice: Invoice, factory: Factory) -> None:
    with pymupdf.open() as document:
        for image in render_pages(invoice, 200):
            angle = factory.random.uniform(-1.5, 1.5)
            scan = degrade(image, factory, 8, angle, 0.4)
            buffer = io.BytesIO()
            scan.save(buffer, format="JPEG", quality=80)
            page = document.new_page(width=A4[0], height=A4[1])
            page.insert_image(page.rect, stream=buffer.getvalue())
        document.save(path, garbage=3, deflate=True)


def write_tiff(path: Path, invoice: Invoice) -> None:
    pages = render_pages(invoice, 200)
    terms = Image.new("L", pages[0].size, 255)
    draw = ImageDraw.Draw(terms)
    draw.text((120, 160), "Payment is due within 30 days.", fill=0, font=ImageFont.load_default(36))
    frames = [*pages, terms]
    frames[0].save(
        path, save_all=True, append_images=frames[1:], compression="tiff_deflate", dpi=(200, 200)
    )


TABLE_HEADER = [
    "Invoice No",
    "Invoice Date",
    "Supplier",
    "Customer",
    "Description",
    "Quantity",
    "Unit Price",
    "Amount",
    "Subtotal",
    "Tax",
    "Total",
    "Currency",
]


def table_rows(invoices: list[Invoice]) -> list[list]:
    """One row per line item, repeating the invoice-level columns."""
    return [
        [
            invoice.invoice_number or "",
            invoice.invoice_date.isoformat() if invoice.invoice_date else "",
            invoice.supplier_name,
            invoice.customer_name,
            item.description,
            int(item.quantity),
            float(item.unit_price),
            float(item.amount),
            float(invoice.subtotal),
            float(invoice.tax),
            float(invoice.total),
            invoice.currency,
        ]
        for invoice in invoices
        for item in invoice.line_items
    ]


def write_csv(path: Path, invoices: list[Invoice]) -> None:
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(TABLE_HEADER)
        writer.writerows(table_rows(invoices))


def write_xls(path: Path, invoices: list[Invoice]) -> None:
    workbook = xlwt.Workbook()
    sheet = workbook.add_sheet("Invoices")
    for r, row in enumerate([TABLE_HEADER, *table_rows(invoices)]):
        for c, value in enumerate(row):
            sheet.write(r, c, value)
    workbook.save(str(path))


def write_xlsx(path: Path, invoice: Invoice) -> None:
    """A formatted workbook: header block and items on one sheet, totals on another."""
    workbook = openpyxl.Workbook()
    items = workbook.active
    items.title = "Invoice"
    items.append(["Supplier", invoice.supplier_name])
    items.append(["Customer", invoice.customer_name])
    items.append(["Invoice Number", invoice.invoice_number or ""])
    items.append(["Invoice Date", invoice.invoice_date])
    items.append(["Currency", invoice.currency])
    items.append([])
    items.append(["Description", "Quantity", "Unit Price", "Amount"])
    for item in invoice.line_items:
        items.append(
            [item.description, int(item.quantity), float(item.unit_price), float(item.amount)]
        )
    totals = workbook.create_sheet("Totals")
    totals.append(["Label", "Value"])
    totals.append(["Subtotal", float(invoice.subtotal)])
    totals.append(["Tax", float(invoice.tax)])
    totals.append(["Total", float(invoice.total)])
    workbook.save(path)


EXTENSIONS = {
    "pdf": ".pdf",
    "scanned_pdf": ".pdf",
    "png_clean": ".png",
    "jpg_noisy": ".jpg",
    "jpg_rotated": ".jpg",
    "png_lowres": ".png",
    "tiff": ".tiff",
    "xlsx": ".xlsx",
    "csv": ".csv",
    "xls": ".xls",
}


def write_document(path: Path, kind: str, invoices: list[Invoice], factory: Factory) -> None:
    match kind:
        case "pdf":
            write_pdf(path, invoices)
        case "scanned_pdf":
            write_scanned_pdf(path, invoices[0], factory)
        case "tiff":
            write_tiff(path, invoices[0])
        case "xlsx":
            write_xlsx(path, invoices[0])
        case "csv":
            write_csv(path, invoices)
        case "xls":
            write_xls(path, invoices)
        case _:
            write_image(path, invoices[0], kind, factory)


# ---------------------------------------------------------------- dataset


class Dataset:
    def __init__(self, directory: Path, factory: Factory) -> None:
        self.directory = directory
        self.factory = factory
        self.documents: list[dict] = []

    def add(
        self,
        name: str,
        kind: str,
        invoices: list[Invoice],
        category: str,
        *,
        defects: tuple[str, ...] = (),
        rules: tuple[str, ...] = (),
        write: bool = True,
        status: str = "processed",
        error_code: str | None = None,
    ) -> dict:
        filename = name if "." in name else f"{name}{EXTENSIONS[kind]}"
        if write:
            write_document(self.directory / filename, kind, invoices, self.factory)
        entry = {
            "file": filename,
            "format": kind,
            "category": category,
            "defects": list(defects),
            "expected_status": status,
            "expected_error_code": error_code,
            "expected_rules": sorted(rules),
            "invoices": [asdict(invoice) for invoice in invoices],
        }
        self.documents.append(entry)
        return entry

    def clean(self, count: int) -> None:
        for index in range(count):
            kind = FORMATS[index % len(FORMATS)]
            self.add(f"clean_{index + 1:03d}_{kind}", kind, [self.factory.invoice()], "clean")

    def batches(self, count: int) -> None:
        """PDFs and spreadsheets that hold several invoices."""
        for index in range(count):
            kind = ("pdf", "csv")[index % 2]
            invoices = [self.factory.invoice() for _ in range(self.factory.random.randint(3, 6))]
            self.add(f"batch_{index + 1:02d}_{kind}", kind, invoices, "multi_invoice")

    def defects(self, count: int) -> None:
        kinds = ("pdf", "scanned_pdf", "png_clean", "xlsx")
        defects = ("wrong_total", "wrong_subtotal", "missing_invoice_number", "missing_date")
        for index in range(count):
            invoice = self.factory.invoice()
            defect = defects[index % len(defects)]
            kind = kinds[(index // len(defects) + index) % len(kinds)]
            if defect == "wrong_total":
                invoice.total += Decimal("10.00")
                rules = ("R07",)
            elif defect == "wrong_subtotal":
                invoice.subtotal += money(max(invoice.subtotal * Decimal("0.1"), Decimal(10)))
                rules = ("R06", "R07")
            elif defect == "missing_invoice_number":
                invoice.invoice_number = None
                rules = ("R01",)
            else:
                invoice.invoice_date = None
                rules = ("R01",)
            self.add(
                f"defect_{index + 1:02d}_{defect}",
                kind,
                [invoice],
                "defect",
                defects=(defect,),
                rules=rules,
            )

    def duplicates(self, pairs: int) -> None:
        for index in range(1, pairs + 1):
            invoice = self.factory.invoice()
            first = self.add(
                f"duplicate_{index}_original", "pdf", [invoice], "exact_duplicate",
                defects=("duplicate_file",), rules=("R10", "R11"),
            )  # fmt: skip
            copy = f"duplicate_{index}_copy.pdf"
            shutil.copy(self.directory / first["file"], self.directory / copy)
            self.add(
                copy, "pdf", [invoice], "exact_duplicate",
                defects=("duplicate_file",), rules=("R10", "R11"), write=False,
            )  # fmt: skip

            original = self.factory.invoice()
            renumbered = Invoice(**{**original.__dict__})
            renumbered.invoice_number = f"{original.invoice_number}-B"
            for label, record in (("original", original), ("renumbered", renumbered)):
                self.add(
                    f"near_duplicate_{index}_{label}", "pdf", [record], "near_duplicate",
                    defects=("near_duplicate",), rules=("R12",),
                )  # fmt: skip

    def cross_checks(self, pairs: int) -> None:
        """A PDF and a spreadsheet of one invoice; every second pair disagrees."""
        for index in range(1, pairs + 1):
            invoice = self.factory.invoice(items=self.factory.random.randint(2, 6))
            record = Invoice(**{**invoice.__dict__})
            mismatch = index % 2 == 0
            if mismatch:
                last = record.line_items[-1]
                changed = Item(last.description, last.quantity, last.unit_price + 5, Decimal(0))
                changed.amount = money(changed.quantity * changed.unit_price)
                record.line_items = [*record.line_items[:-1], changed]
                difference = changed.amount - last.amount
                record.subtotal += difference
                record.total += difference
            defects = ("cross_mismatch",) if mismatch else ()
            rules = ("R14",) if mismatch else ()
            category = "cross_check"
            self.add(
                f"cross_{index}_invoice", "pdf", [invoice], category,
                defects=defects, rules=rules,
            )  # fmt: skip
            kind = "xlsx" if index % 2 else "csv"
            self.add(
                f"cross_{index}_ledger", kind, [record], category, defects=defects, rules=rules
            )

    def corrupt(self) -> None:
        base = self.directory / "corrupt_source.pdf"
        write_pdf(base, [self.factory.invoice()])
        whole = base.read_bytes()
        base.unlink()
        failures = {
            "corrupt_empty.pdf": (b"", "EMPTY_FILE"),
            "corrupt_truncated.pdf": (whole[: len(whole) // 3], "CORRUPT_FILE"),
            "corrupt_garbage.xlsx": (b"PK\x03\x04" + b"broken" * 40, "CORRUPT_FILE"),
        }
        for name, (content, code) in failures.items():
            (self.directory / name).write_bytes(content)
            self.add(
                name, name.rsplit(".", 1)[1], [], "corrupt",
                defects=("corrupt",), write=False, status="failed", error_code=code,
            )  # fmt: skip
        protected = self.directory / "corrupt_protected.pdf"
        with pymupdf.open() as document:
            document.new_page().insert_text((60, 80), "Locked")
            document.save(
                protected,
                encryption=pymupdf.PDF_ENCRYPT_AES_256,
                owner_pw="owner-secret",
                user_pw="user-secret",
            )
        self.add(
            protected.name, "pdf", [], "corrupt",
            defects=("password_protected",), write=False,
            status="failed", error_code="PASSWORD_PROTECTED",
        )  # fmt: skip
        image = render_pages(self.factory.invoice(), 72)[0]
        image.save(self.directory / "corrupt_wrong_extension.pdf", format="PNG")
        self.add(
            "corrupt_wrong_extension.pdf", "pdf", [], "corrupt",
            defects=("wrong_extension",), write=False,
            status="rejected_at_upload", error_code="UNSUPPORTED_TYPE",
        )  # fmt: skip


def _to_json(value: object) -> str:
    if isinstance(value, Decimal | date):
        return str(value)
    raise TypeError(type(value).__name__)


def generate(directory: Path, n: int, seed: int) -> list[dict]:
    """Write `n` documents and labels.json into `directory`, replacing earlier output."""
    if n < 30:
        raise ValueError("n must be at least 30 so that every category is present")
    directory.mkdir(parents=True, exist_ok=True)
    for old in directory.iterdir():
        if old.is_file():
            old.unlink()
    dataset = Dataset(directory, Factory(seed))
    dataset.corrupt()  # 5 files
    dataset.duplicates(pairs=max(1, n // 40))  # 4 files per pair
    dataset.cross_checks(pairs=max(2, n // 20))  # 2 files per pair
    dataset.batches(max(2, n // 20))
    dataset.defects(max(4, n // 8))
    dataset.clean(n - len(dataset.documents))
    labels = {"seed": seed, "count": len(dataset.documents), "documents": dataset.documents}
    (directory / "labels.json").write_text(
        json.dumps(labels, indent=1, default=_to_json), encoding="utf-8"
    )
    return dataset.documents


def generate_large(directory: Path, pages: int, seed: int) -> dict:
    """One digital PDF of about `pages` pages holding many invoices, with its labels."""
    directory = directory / "large"
    directory.mkdir(parents=True, exist_ok=True)
    factory = Factory(seed)
    invoices: list[Invoice] = []
    used = 0
    while used < pages:
        # Mostly one or two pages each.
        long = factory.random.random() < 0.3 and pages - used >= 2
        items = factory.random.randint(25, 40) if long else factory.random.randint(2, 20)
        invoice = factory.invoice(items=items)
        invoices.append(invoice)
        used += 2 if long else 1
    path = directory / f"large_{used}_pages.pdf"
    write_pdf(path, invoices)
    labels = {
        "seed": seed,
        "file": path.name,
        "pages": used,
        "invoices": [asdict(invoice) for invoice in invoices],
    }
    (directory / "large_labels.json").write_text(
        json.dumps(labels, default=_to_json), encoding="utf-8"
    )
    return labels


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--n", type=int, default=80, help="number of documents (at least 30)")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--large-pdf", action="store_true", help="only build the large PDF")
    parser.add_argument("--pages", type=int, default=1000)
    arguments = parser.parse_args()
    if arguments.large_pdf:
        labels = generate_large(arguments.out, arguments.pages, arguments.seed)
        print(
            f"{labels['file']}: {labels['pages']} pages, {len(labels['invoices'])} invoices "
            f"in {arguments.out / 'large'}"
        )
        return
    documents = generate(arguments.out, arguments.n, arguments.seed)
    counts: dict[str, int] = {}
    for document in documents:
        counts[document["category"]] = counts.get(document["category"], 0) + 1
    print(f"{len(documents)} documents in {arguments.out}: {counts}")


if __name__ == "__main__":
    main()
