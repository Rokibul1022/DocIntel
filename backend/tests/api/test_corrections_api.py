from datetime import date

import pytest
from sqlalchemy import select

from app.db.models import Correction, Extraction
from tests.fixtures.make_fixtures import invoice_lines

UNKNOWN = "00000000-0000-0000-0000-000000000000"


@pytest.fixture
def wrong_total(add_file, process, invoice_pdf):
    """An invoice whose total does not add up (rule R07)."""
    document_id = add_file(invoice_pdf("bad.pdf", invoice_lines("INV-1", total="500.00")))
    process(document_id)
    return str(document_id)


def patch(client, document_id, body, query=""):
    return client.patch(f"/api/documents/{document_id}/result{query}", json=body)


def test_correction_creates_a_version_logs_it_and_revalidates(client, wrong_total, sessions):
    response = patch(client, wrong_total, {"total": "199.10"})

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "done"
    invoice = body["invoice"]
    assert invoice["version"] == 2
    assert invoice["validation_errors"] == []
    total = invoice["fields"]["total"]
    assert (total["value"], total["confidence"]) == ("199.10", 1.0)
    assert (total["evidence"], total["flags"]) == ("manual_correction", ["manual_correction"])
    assert invoice["fields"]["supplier_name"]["value"] == "ACME SUPPLIES LTD"
    assert len(invoice["line_items"]) == 2
    with sessions() as session:
        (log,) = session.scalars(select(Correction)).all()
        versions = session.scalars(select(Extraction).order_by(Extraction.version)).all()
    assert (log.field, log.old_value, log.new_value) == ("total", "500.00", "199.10")
    assert log.extraction_id == versions[1].id
    assert [(v.version, v.is_current) for v in versions] == [(1, False), (2, True)]
    assert str(versions[0].total) == "500.00"  # history is preserved


def test_correction_that_is_still_wrong_stays_in_review(client, wrong_total):
    body = patch(client, wrong_total, {"total": "400"}).json()

    assert body["status"] == "needs_review"
    assert [e["rule"] for e in body["invoice"]["validation_errors"]] == ["R07"]


def test_null_clears_a_value(client, wrong_total):
    body = patch(client, wrong_total, {"total": None, "customer_name": "  "}).json()

    assert body["invoice"]["fields"]["total"]["value"] is None
    assert body["invoice"]["fields"]["customer_name"]["value"] is None
    rules = {e["rule"] for e in body["invoice"]["validation_errors"]}
    assert {"R01", "R02"} <= rules


def test_text_and_date_fields(client, wrong_total):
    body = patch(
        client, wrong_total, {"invoice_date": "2026-02-01", "currency": "EUR", "total": "199.10"}
    ).json()

    fields = body["invoice"]["fields"]
    assert fields["invoice_date"]["value"] == str(date(2026, 2, 1))
    assert fields["currency"]["value"] == "EUR"


def test_line_items_can_be_replaced(client, wrong_total, sessions):
    items = [{"description": "All widgets", "quantity": "1", "unit_price": "181", "amount": "181"}]

    body = patch(client, wrong_total, {"line_items": items, "total": "199.10"}).json()

    (line,) = body["invoice"]["line_items"]
    assert (line["description"], line["amount"]) == ("All widgets", "181.00")
    with sessions() as session:
        fields = set(session.scalars(select(Correction.field)))
    assert fields == {"line_items", "total"}


def test_confirming_a_value_does_not_log_a_change(client, wrong_total, sessions):
    patch(client, wrong_total, {"supplier_name": "ACME SUPPLIES LTD"})

    with sessions() as session:
        assert session.scalars(select(Correction)).all() == []


def test_correction_updates_cross_checked_documents(
    client, wrong_total, add_file, process, csv_file
):
    ledger = add_file(
        csv_file("l.csv", ["Invoice No,Supplier,Total", "INV-1,ACME SUPPLIES LTD,199.10"])
    )
    process(ledger)
    before = client.get(f"/api/documents/{ledger}/result").json()
    assert "R14" in [e["rule"] for e in before["invoices"][0]["validation_errors"]]

    patch(client, wrong_total, {"total": "199.10"})

    after = client.get(f"/api/documents/{ledger}/result").json()
    assert "R14" not in [e["rule"] for e in after["invoices"][0]["validation_errors"]]
    assert after["invoices"][0]["cross_checks"][0]["result"] == "match"


def test_several_invoices_need_an_index(client, add_file, process, invoice_pdf):
    document_id = add_file(invoice_pdf("two.pdf", invoice_lines("INV-31"), invoice_lines("INV-32")))
    process(document_id)

    ambiguous = patch(client, document_id, {"tax": "18.10"})
    chosen = patch(client, document_id, {"customer_name": "Contoso"}, "?invoice_index=2")
    missing = patch(client, document_id, {"tax": "1"}, "?invoice_index=3")

    assert ambiguous.status_code == 422
    assert ambiguous.json()["error"]["code"] == "INVOICE_INDEX_REQUIRED"
    assert chosen.json()["invoice"]["invoice_index"] == 2
    assert missing.status_code == 404


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"unknown_field": "x"},
        {"total": "abc"},
        {"total": "1.234"},
        {"total": "1" * 30},
        {"currency": "dollars"},
        {"invoice_date": "2026-13-01"},
        {"supplier_name": "x" * 501},
        {"line_items": [{"price": 1}]},
    ],
)
def test_invalid_corrections(client, wrong_total, body):
    response = patch(client, wrong_total, body)

    assert response.status_code == 422
    assert "error" in response.json()


def test_unknown_document(client):
    assert patch(client, UNKNOWN, {"total": "1"}).status_code == 404


def test_failed_document_cannot_be_corrected(client, add_document, process):
    document_id = add_document("garbage.pdf")
    process(document_id)

    assert patch(client, document_id, {"total": "1"}).status_code == 409
