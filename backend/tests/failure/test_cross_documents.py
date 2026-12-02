"""Duplicates and cross-verification between documents processed at different times."""

from sqlalchemy import select

from app.db.models import CrossCheck, Document, Extraction, ValidationError
from app.workers.queue import requeue
from tests.fixtures.make_fixtures import invoice_lines

LEDGER_HEADER = "Invoice No,Date,Supplier,Customer,Total,Tax,Currency"


def ledger_row(number, total="199.10"):
    return f"{number},2026-03-14,ACME SUPPLIES LTD,Northwind Traders,{total},18.10,USD"


def state(sessions, document_id):
    with sessions() as session:
        status = session.get_one(Document, document_id).status
        rules = session.scalars(
            select(ValidationError.rule)
            .join(Extraction, Extraction.id == ValidationError.extraction_id)
            .where(Extraction.document_id == document_id, Extraction.is_current)
            .order_by(ValidationError.rule)
        ).all()
        checks = session.scalars(
            select(CrossCheck.result).where(CrossCheck.doc_a == document_id).order_by(CrossCheck.id)
        ).all()
    return status, rules, checks


def test_matching_pdf_and_excel_agree(sessions, add_file, process, invoice_pdf, csv_file):
    pdf = add_file(invoice_pdf("inv.pdf", invoice_lines("INV-500")))
    process(pdf)
    assert state(sessions, pdf) == ("done", [], ["no_counterpart"])

    ledger = add_file(csv_file("ledger.csv", [LEDGER_HEADER, ledger_row("INV-500")]))
    process(ledger)

    # Matching a spreadsheet record is verification, not a duplicate.
    assert state(sessions, ledger) == ("done", [], ["match"])
    assert state(sessions, pdf) == ("done", [], ["match"])


def test_mismatch_flags_both_documents(sessions, add_file, process, invoice_pdf, csv_file):
    pdf = add_file(invoice_pdf("inv.pdf", invoice_lines("INV-500")))
    process(pdf)

    ledger = add_file(
        csv_file("ledger.csv", [LEDGER_HEADER, ledger_row("INV-500", total="250.00")])
    )
    process(ledger)

    for document_id in (pdf, ledger):
        status, rules, checks = state(sessions, document_id)
        assert status == "needs_review"
        assert "R14" in rules
        assert checks == ["mismatch"]
    with sessions() as session:
        difference = session.scalar(select(CrossCheck.differences).where(CrossCheck.doc_a == pdf))
    assert difference == [{"field": "total", "this": "199.10", "other": "250.00"}]


def test_same_invoice_in_two_pdfs_is_a_duplicate_on_both(sessions, add_file, process, invoice_pdf):
    first = add_file(invoice_pdf("first.pdf", invoice_lines("INV-600")))
    process(first)
    second = add_file(invoice_pdf("second.pdf", [*invoice_lines("INV-600"), "Copy for accounts"]))
    process(second)

    for document_id in (first, second):
        status, rules, checks = state(sessions, document_id)
        assert (status, checks) == ("needs_review", ["match"])
        assert "R10" in rules and "R11" not in rules


def test_identical_file_uploaded_twice(sessions, add_file, process, invoice_pdf):
    path = invoice_pdf("same.pdf", invoice_lines("INV-700"))
    first, second = add_file(path), add_file(path, "again.pdf")
    process(first)
    process(second)

    for document_id in (first, second):
        assert {"R10", "R11"} <= set(state(sessions, document_id)[1])


def test_near_duplicate(sessions, add_file, process, invoice_pdf):
    first = add_file(invoice_pdf("a.pdf", invoice_lines("INV-801")))
    second = add_file(invoice_pdf("b.pdf", invoice_lines("INV-802")))
    process(first)
    process(second)

    for document_id in (first, second):
        status, rules, _ = state(sessions, document_id)
        assert (status, rules) == ("done", ["R12"])  # one warning is not enough for review


def test_reprocessing_clears_stale_flags_on_the_other_document(
    sessions, settings, add_file, process, invoice_pdf, csv_file
):
    pdf = add_file(invoice_pdf("inv.pdf", invoice_lines("INV-900")))
    path = csv_file("ledger.csv", [LEDGER_HEADER, ledger_row("INV-900", total="1.00")])
    ledger = add_file(path)
    process(pdf)
    process(ledger)
    assert "R14" in state(sessions, pdf)[1]

    # The ledger is corrected on disk and processed again.
    with sessions() as session:
        stored = settings.upload_dir / session.get_one(Document, ledger).stored_path
    stored.write_text(f"{LEDGER_HEADER}\n{ledger_row('INV-900')}\n", encoding="utf-8")
    with sessions() as session:
        requeue(session, [session.get_one(Document, ledger)], lambda _: None)
    process(ledger)

    assert state(sessions, pdf) == ("done", [], ["match"])
    assert state(sessions, ledger) == ("done", [], ["match"])
