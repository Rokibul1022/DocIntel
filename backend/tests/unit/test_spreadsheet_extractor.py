from datetime import date
from decimal import Decimal

import openpyxl
import pytest

from app.extraction.extract import InvoiceExtractor
from app.extraction.spreadsheet_extractor import SpreadsheetExtractor, match_header
from app.extraction.types import CONFLICTING, UNPARSEABLE, SourcePage
from app.ingestion.filetype import FileKind
from app.ingestion.router import ingest
from app.ingestion.spreadsheet import read_workbook
from tests.fakes import FakeClient


def run(path, kind, settings, client=None):
    client = client or FakeClient()
    pages = [
        SourcePage(p.page_no, p.text, sheet_name=p.sheet_name, method="sheet")
        for p in ingest(path, path.name, settings).pages
    ]
    extractor = SpreadsheetExtractor(InvoiceExtractor(client, settings))
    results = extractor.extract(read_workbook(path, kind, settings), pages)
    return results, extractor, client


@pytest.mark.parametrize(
    ("header", "name"),
    [
        ("Invoice No.", "invoice_number"),
        ("INVOICE #", "invoice_number"),
        ("Invoice Numbr", "invoice_number"),
        ("Qty", "quantity"),
        ("Unit Price (USD)", "unit_price"),
        ("Vendor_Name", "supplier_name"),
        ("VAT", "tax"),
        ("Warehouse", None),
        ("", None),
    ],
)
def test_match_header(header, name):
    assert match_header(header) == name


def test_line_item_sheet_with_totals_on_another_sheet(fixture_files, settings):
    results, _, client = run(fixture_files["invoice.xlsx"], FileKind.XLSX, settings)

    (invoice,) = results
    assert invoice.fields["invoice_number"].value == "INV-2041"
    assert invoice.fields["subtotal"].value == Decimal("181")
    assert invoice.fields["tax"].value == Decimal("18.1")
    assert invoice.fields["total"].value == Decimal("199.1")
    assert [item.amount for item in invoice.line_items] == [Decimal(100), Decimal(81)]
    assert "Widget A" in invoice.line_items[0].evidence
    assert invoice.fields["supplier_name"].value is None  # never inferred from a title
    assert client.requests == []  # clear headers need no model


def test_details_block_above_the_item_table(tmp_path, settings):
    path = tmp_path / "layout.xlsx"
    workbook = openpyxl.Workbook()
    sheet = workbook.active
    sheet.title = "Invoice"
    for row in (
        ["Supplier", "Padma Logistics Ltd"],
        ["Customer", "Harbour View Hotel"],
        ["Invoice Number", "PLL-2600045"],
        ["Invoice Date", date(2026, 1, 8)],
        ["Currency", "BDT"],
        [],
        ["Description", "Quantity", "Unit Price", "Amount"],
        ["Freight handling", 2, 50.0, 100.0],
        ["Packaging film roll", 1, 20.5, 20.5],
    ):
        sheet.append(row)
    totals = workbook.create_sheet("Totals")
    for row in (["Label", "Value"], ["Subtotal", 120.5], ["Tax", 0], ["Total", 120.5]):
        totals.append(row)
    workbook.save(path)

    results, _, client = run(path, FileKind.XLSX, settings)

    (invoice,) = results
    values = {name: field.value for name, field in invoice.fields.items()}
    assert values == {
        "invoice_number": "PLL-2600045",
        "invoice_date": date(2026, 1, 8),
        "supplier_name": "Padma Logistics Ltd",
        "customer_name": "Harbour View Hotel",
        "subtotal": Decimal("120.5"),
        "tax": Decimal("0"),
        "total": Decimal("120.5"),
        "currency": "BDT",
    }
    assert [item.description for item in invoice.line_items] == [
        "Freight handling",
        "Packaging film roll",
    ]
    supplier = invoice.fields["supplier_name"]
    assert (supplier.page, supplier.evidence.startswith("Supplier | Padma")) == (1, True)
    assert client.requests == []


def test_xls(fixture_files, settings):
    results, _, _ = run(fixture_files["legacy.xls"], FileKind.XLS, settings)

    assert results[0].fields["invoice_number"].value == "INV-2041"
    assert len(results[0].line_items) == 2


def test_ledger_gives_one_invoice_per_row(csv_file, settings):
    path = csv_file(
        "ledger.csv",
        [
            "Invoice No,Date,Supplier,Amount,Currency",
            "A-1,2026-01-05,Acme Ltd,100.00,USD",
            "A-2,2026-01-06,Globex Inc,250.50,USD",
        ],
    )

    results, _, _ = run(path, FileKind.CSV, settings)

    assert [r.invoice_index for r in results] == [1, 2]
    assert [r.fields["total"].value for r in results] == [Decimal("100.00"), Decimal("250.50")]
    assert results[1].fields["supplier_name"].value == "Globex Inc"
    assert results[1].fields["total"].evidence.startswith("A-2")
    assert results[0].line_items == []


def test_total_column_that_varies_per_row_is_a_line_amount(csv_file, settings):
    path = csv_file(
        "lines.csv",
        ["Invoice No,Description,Qty,Total", "A-1,Pen,2,4.00", "A-1,Ink,1,9.00"],
    )

    (invoice,) = run(path, FileKind.CSV, settings)[0]

    assert [item.amount for item in invoice.line_items] == [Decimal("4.00"), Decimal("9.00")]
    assert invoice.fields["total"].value is None  # never added up


def test_total_row_inside_a_table_is_not_a_line_item(csv_file, settings):
    path = csv_file(
        "totals.csv",
        [
            "Invoice No: B-7",
            "Description,Qty,Amount",
            "Pen,2,4.00",
            "Subtotal,,4.00",
            "VAT,,0.40",
            "Grand Total,,4.40",
        ],
    )

    (invoice,) = run(path, FileKind.CSV, settings)[0]

    assert invoice.fields["invoice_number"].value == "B-7"
    assert invoice.fields["total"].value == Decimal("4.40")
    assert invoice.fields["tax"].value == Decimal("0.40")
    assert [item.description for item in invoice.line_items] == ["Pen"]


def test_disagreeing_cells_become_null(csv_file, settings):
    path = csv_file(
        "conflict.csv",
        ["Invoice No,Description,Supplier,Amount", "A-1,Pen,Acme,1", "A-1,Ink,Globex,2"],
    )

    (invoice,) = run(path, FileKind.CSV, settings)[0]

    supplier = invoice.fields["supplier_name"]
    assert supplier.value is None and supplier.flags == [CONFLICTING]


def test_unreadable_cells_are_flagged(csv_file, settings):
    path = csv_file("bad.csv", ["Invoice No,Description,Qty,Amount,Total", "A-1,Pen,two,x,abc"])

    (invoice,) = run(path, FileKind.CSV, settings)[0]

    assert invoice.fields["total"].flags == [UNPARSEABLE]
    assert invoice.line_items[0].flags == {
        "quantity": [UNPARSEABLE],
        "amount": [UNPARSEABLE],
    }


def test_ambiguous_headers_ask_the_model(csv_file, settings):
    path = csv_file("odd.csv", ["Ref,Thing,Cost EUR", "A-1,Pen,4.00", "A-2,Ink,9.00"])
    mapping = {
        "mapping": {
            "ref": "invoice_number",
            "thing": "description",
            "cost eur": "amount",
            "invented": "total",
        }
    }

    results, extractor, client = run(path, FileKind.CSV, settings, FakeClient([mapping]))

    assert len(client.requests) == 1
    assert "Headers: [" in client.requests[0][1]
    assert [r.fields["invoice_number"].value for r in results] == ["A-1", "A-2"]
    assert results[0].line_items[0].confidence == 0.8
    assert extractor.used_models == ["fake-model"]


def test_sheet_that_is_not_tabular_invoice_data(csv_file, settings):
    path = csv_file("notes.csv", ["Topic,Notes", "Meeting,Discuss budget"])

    assert run(path, FileKind.CSV, settings)[0] is None
