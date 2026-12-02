"""Every rule: a passing case, a failing case and the tolerance edges."""

from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal

import pytest

from app.db.models import Document, Extraction
from app.validation import crossverify
from app.validation.decide import needs_review, status_for
from app.validation.duplicates import duplicate_issues, family
from app.validation.rules import InvoiceData, LineData, RuleConfig, Severity, run_rules

TODAY = date(2026, 6, 1)
CONFIG = RuleConfig(today=TODAY)
D = Decimal


def line(number, quantity="1", price="10.00", amount="10.00"):
    to = lambda v: None if v is None else D(v)  # noqa: E731
    return LineData(number, "item", to(quantity), to(price), to(amount))


GOOD = InvoiceData(
    invoice_number="INV-1",
    invoice_date=date(2026, 5, 1),
    supplier_name="Acme",
    customer_name="Northwind",
    subtotal=D("20.00"),
    tax=D("2.00"),
    total=D("22.00"),
    currency="USD",
    lines=(line(1), line(2)),
)


def rules_hit(data, config=CONFIG):
    return [(issue.rule, issue.field) for issue in run_rules(data, config)]


def codes(data):
    return {issue.rule for issue in run_rules(data, CONFIG)}


def test_good_invoice_has_no_issues():
    assert run_rules(GOOD, CONFIG) == []
    assert status_for([[]]) == "done"


@pytest.mark.parametrize("name", ["invoice_number", "invoice_date", "supplier_name", "total"])
def test_r01_required_fields(name):
    issues = run_rules(replace(GOOD, **{name: None}), CONFIG)
    assert [(i.rule, i.severity, i.field) for i in issues] == [("R01", Severity.ERROR, name)]


@pytest.mark.parametrize("name", ["customer_name", "currency", "tax"])
def test_r02_recommended_fields(name):
    issues = run_rules(replace(GOOD, **{name: None}), CONFIG)
    assert [(i.rule, i.severity, i.field) for i in issues] == [("R02", Severity.WARNING, name)]


def test_r03_negative_values():
    data = replace(GOOD, subtotal=D("-20"), tax=D("-2"), total=D("-22"), lines=())
    assert ("R03", "total") in rules_hit(data)
    negative_line = replace(GOOD, lines=(line(1, amount="-10.00"), line(2, amount="30.00")))
    assert ("R03", "line_items[1].amount") in rules_hit(negative_line)


def test_r03_credit_note_may_be_negative():
    data = replace(
        GOOD,
        subtotal=D("-20"),
        tax=D("-2"),
        total=D("-22"),
        lines=(line(1, "1", "-10", "-10"), line(2, "1", "-10", "-10")),
        field_meta={"_document": {"credit_note": True}},
    )
    assert codes(data) == set()


def test_r03_unreadable_numbers():
    meta = {
        "total": {"flags": ["unparseable_value"]},
        "_line_items": [{"flags": {"quantity": ["unparseable_value"]}}],
    }
    hits = rules_hit(replace(GOOD, total=None, field_meta=meta))
    assert ("R03", "total") in hits
    assert ("R03", "line_items[1].quantity") in hits


@pytest.mark.parametrize(
    ("value", "fails"),
    [
        (TODAY, False),
        (TODAY + timedelta(days=30), False),
        (TODAY + timedelta(days=31), True),
        (date(2000, 1, 1), False),
        (date(1999, 12, 31), True),
    ],
)
def test_r04_date_range(value, fails):
    assert ("R04" in codes(replace(GOOD, invoice_date=value))) is fails


def test_r04_unreadable_date():
    meta = {"invoice_date": {"flags": ["unparseable_value"]}}
    assert "R04" in codes(replace(GOOD, invoice_date=None, field_meta=meta))


@pytest.mark.parametrize(("currency", "fails"), [("BDT", False), ("ZZZ", True)])
def test_r05_currency(currency, fails):
    assert ("R05" in codes(replace(GOOD, currency=currency))) is fails


@pytest.mark.parametrize(
    ("amounts", "subtotal", "fails"),
    [
        (["10.00", "10.00"], "20.00", False),
        (["10.00", "10.10"], "20.00", False),  # 0.5% of 20.00 = 0.10, at the edge
        (["10.00", "10.11"], "20.00", True),
        (["0.50", "0.52"], "1.00", False),  # 0.01 per line = 0.02, at the edge
        (["0.50", "0.53"], "1.00", True),
    ],
)
def test_r06_line_sum(amounts, subtotal, fails):
    data = replace(
        GOOD,
        subtotal=D(subtotal),
        tax=D(0),
        total=D(subtotal),
        lines=tuple(line(n, amount=a, quantity=None) for n, a in enumerate(amounts, 1)),
    )
    assert ("R06" in codes(data)) is fails


def test_r06_is_skipped_when_a_line_amount_is_unknown():
    data = replace(GOOD, lines=(line(1), line(2, amount=None)))
    assert "R06" not in codes(data)


@pytest.mark.parametrize(
    ("total", "fails"),
    [("22.00", False), ("22.01", False), ("21.99", False), ("22.02", True), ("21.98", True)],
)
def test_r07_total(total, fails):
    assert ("R07" in codes(replace(GOOD, total=D(total)))) is fails


@pytest.mark.parametrize(("amount", "fails"), [("10.01", False), ("10.02", True)])
def test_r08_line_math(amount, fails):
    data = replace(GOOD, lines=(line(1, amount=amount), line(2)))
    assert ("R08" in codes(data)) is fails


@pytest.mark.parametrize(
    ("tax", "fails"), [("0.00", False), ("6.00", False), ("6.01", True), ("-0.01", True)]
)
def test_r09_tax_rate(tax, fails):
    data = replace(GOOD, tax=D(tax), total=D("20") + D(tax))
    assert ("R09" in codes(data)) is fails


@pytest.mark.parametrize(("confidence", "fails"), [(60.0, False), (59.9, True), (None, False)])
def test_r13_ocr_confidence(confidence, fails):
    assert ("R13" in codes(replace(GOOD, ocr_confidence=confidence))) is fails


@pytest.mark.parametrize(("confidence", "fails"), [(0.6, False), (0.59, True)])
def test_r13_field_confidence(confidence, fails):
    data = replace(GOOD, field_meta={"total": {"confidence": confidence}})
    assert (("R13", "total") in rules_hit(data)) is fails


def test_unverified_value_is_reported_and_forces_review():
    meta = {
        "customer_name": {"flags": ["unverified_value"]},
        "_line_items": [{"flags": {"amount": ["unverified_value"]}}],
    }
    issues = run_rules(replace(GOOD, field_meta=meta), CONFIG)

    unverified = [i for i in issues if i.rule == "UNVERIFIED"]
    assert [i.field for i in unverified] == ["customer_name", "line_items[1].amount"]
    assert needs_review(unverified[:1])


@pytest.mark.parametrize(
    ("document", "rule"),
    [({"error": "LLM_INVALID_JSON"}, "EXTRACTION_FAILED"), ({"is_invoice": False}, "NOT_INVOICE")],
)
def test_failed_or_non_invoice_reports_only_that(document, rule):
    issues = run_rules(InvoiceData(field_meta={"_document": document}), CONFIG)
    assert [i.rule for i in issues] == [rule]


def test_multiple_invoices_flag():
    meta = {"_document": {"multiple_invoices_detected": True}}
    assert "MULTIPLE_INVOICES" in codes(replace(GOOD, field_meta=meta))


def test_review_policy():
    warning = run_rules(replace(GOOD, tax=None), CONFIG)
    assert not needs_review(warning)
    assert needs_review(run_rules(replace(GOOD, tax=None, currency=None), CONFIG))
    assert needs_review(run_rules(replace(GOOD, total=None), CONFIG))
    assert status_for([]) == "needs_review"
    assert status_for([[]], ["rows_truncated: x"]) == "needs_review"
    assert status_for([[], warning]) == "done"


def record(**values):
    return Extraction(id=values.pop("id", 1), invoice_number="INV-1", **values)


def doc(name, kind):
    return Document(filename=name, file_type=kind)


def test_r10_duplicate_only_within_the_same_family():
    mine = record(supplier_name="Acme")
    pdf_copy = (record(id=2, supplier_name="ACME"), doc("copy.png", "png"))
    ledger = (record(id=3, supplier_name="Acme"), doc("ledger.xlsx", "xlsx"))

    issues = duplicate_issues(mine, doc("a.pdf", "pdf"), [pdf_copy, ledger], [], [])

    assert [i.rule for i in issues] == ["R10"]
    assert "copy.png" in issues[0].message and "ledger" not in issues[0].message
    assert family("csv") == family("xls") == "sheet"


def test_r10_needs_a_supplier():
    mine = record(supplier_name=None)
    other = (record(id=2, supplier_name="Acme"), doc("b.pdf", "pdf"))
    assert duplicate_issues(mine, doc("a.pdf", "pdf"), [other], [], []) == []


def test_r11_and_r12():
    near = (record(id=2, supplier_name="Acme"), doc("b.pdf", "pdf"))
    issues = duplicate_issues(record(), doc("a.pdf", "pdf"), [], [doc("same.pdf", "pdf")], [near])
    assert [(i.rule, i.severity) for i in issues] == [
        ("R11", Severity.ERROR),
        ("R12", Severity.WARNING),
    ]


@pytest.mark.parametrize(
    ("change", "different"),
    [
        ({}, []),
        ({"total": D("22.01")}, []),
        ({"total": D("22.02")}, ["total"]),
        ({"invoice_date": date(2026, 5, 2)}, ["invoice_date"]),
        ({"currency": "EUR"}, ["currency"]),
        ({"tax": None}, []),  # a missing value is not a mismatch
        ({"lines": ()}, []),
        ({"lines": (line(1),)}, ["line_count"]),
        ({"lines": (line(1), line(2, amount="11.00"))}, ["line_amounts"]),
    ],
)
def test_r14_comparison(change, different):
    result = crossverify.compare(GOOD, replace(GOOD, **change), D("0.01"))
    assert [d["field"] for d in result] == different


def test_r14_issue_names_the_other_file():
    differences = crossverify.compare(GOOD, replace(GOOD, total=D(30)), D("0.01"))
    issue = crossverify.mismatch_issue("ledger.xlsx", differences)
    assert (issue.rule, issue.severity, issue.field) == ("R14", Severity.ERROR, "total")
    assert "ledger.xlsx" in issue.message and "30" in issue.message
