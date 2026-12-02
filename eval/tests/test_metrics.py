import pytest
from metrics import (
    FIELDS,
    compute,
    count_matches,
    match_invoices,
    percentile,
    precision_recall,
    same_line,
    same_value,
    timing,
)

TRUTH = {
    "invoice_number": "A-1",
    "invoice_date": "2026-01-05",
    "supplier_name": "Acme Ltd",
    "customer_name": "Northwind",
    "subtotal": "100.00",
    "tax": "10.00",
    "total": "110.00",
    "currency": "USD",
    "line_items": [
        {"description": "Pen", "quantity": "2", "unit_price": "50.00", "amount": "100.00"}
    ],
}


def extraction(model="m", rules=(), **changes):
    fields = {name: TRUTH[name] for name in FIELDS} | changes
    line = {"description": "pen", "quantity": "2.0000", "unit_price": "50", "amount": "100.00"}
    return {
        "model": model,
        "fields": fields,
        "line_items": [line],
        "rules": list(rules),
        "unverified": 0,
    }


def label(name="a.pdf", status="processed", rules=(), invoices=(TRUTH,), code=None):
    return {
        "file": name,
        "format": "pdf",
        "category": "clean",
        "expected_status": status,
        "expected_error_code": code,
        "expected_rules": list(rules),
        "invoices": list(invoices),
    }


def result(status="done", invoices=None, code=None):
    return {
        "status": status,
        "error_code": code,
        "invoices": [extraction()] if invoices is None else invoices,
        "processing_s": 2.0,
        "wall_s": 3.0,
    }


@pytest.mark.parametrize(
    ("field", "expected", "actual", "correct"),
    [
        ("total", "110.00", "110.01", True),
        ("total", "110.00", "110.02", False),
        ("total", "110.00", None, False),
        ("total", None, None, True),
        ("total", None, "1.00", False),
        ("supplier_name", "Acme Ltd", "  ACME   ltd ", True),
        ("supplier_name", "Acme Ltd", "Acme", False),
        ("invoice_date", "2026-01-05", "2026-05-01", False),
        ("subtotal", "1.00", "abc", False),
    ],
)
def test_same_value(field, expected, actual, correct):
    assert same_value(field, expected, actual) is correct


def test_invoices_are_paired_by_number_then_order():
    truth = [{"invoice_number": "A"}, {"invoice_number": None}, {"invoice_number": "C"}]
    predicted = [
        {"fields": {"invoice_number": "c"}},
        {"fields": {"invoice_number": "x"}},
    ]

    pairs, extra = match_invoices(truth, predicted)

    assert pairs[2][1] is predicted[0]
    assert pairs[0][1] is predicted[1]
    assert pairs[1][1] is None
    assert extra == []


def test_line_matching_is_one_to_one():
    expected = TRUTH["line_items"] * 2
    assert count_matches(expected, extraction()["line_items"], same_line) == 1
    wrong = [{**extraction()["line_items"][0], "quantity": "3"}]
    assert count_matches(expected, wrong, same_line) == 0


def test_precision_recall_and_percentiles():
    scores = precision_recall(8, 2, 0)
    assert (scores["precision"], scores["recall"], scores["f1"]) == (0.8, 1.0, 0.8889)
    assert precision_recall(0, 0, 0)["precision"] is None
    assert percentile([1, 2, 3, 4], 50) == 2.5
    assert percentile([5], 95) == 5
    assert timing([]) == {"documents": 0}


def test_perfect_run():
    metrics, rows = compute([label()], {"a.pdf": result()})

    assert metrics["fields"]["overall"] == {"correct": 8, "total": 8, "accuracy": 1.0}
    assert metrics["line_items"]["all_four_values"]["f1"] == 1.0
    assert metrics["documents"]["success_rate"] == 1.0
    assert metrics["mismatches"] == []
    assert rows[0]["fields_correct"] == 8


def test_a_failed_document_counts_against_accuracy_and_success():
    labels = [label(), label("b.pdf")]
    results = {"a.pdf": result(), "b.pdf": result("failed", [], "LLM_RATE_LIMITED")}

    metrics, _ = compute(labels, results)

    assert metrics["fields"]["overall"]["accuracy"] == 0.5
    assert metrics["fields"]["processed_documents_only"]["accuracy"] == 1.0
    assert metrics["documents"]["success_rate"] == 0.5
    assert metrics["documents"]["failures_by_reason"] == {"LLM_RATE_LIMITED": 1}
    assert metrics["invoices"]["missing"] == 1
    assert metrics["line_items"]["all_four_values"]["recall"] == 0.5


def test_expected_failures_are_reported_as_expected():
    corrupt = label("c.pdf", status="failed", invoices=(), code="CORRUPT_FILE")

    metrics, _ = compute([corrupt], {"c.pdf": result("failed", [], "CORRUPT_FILE")})

    assert metrics["documents"]["outcome_as_expected_rate"] == 1.0
    assert metrics["documents"]["failure_rate"] == 1.0
    assert metrics["fields"]["overall"] is None


def test_null_correctness_and_hallucination():
    truth = {**TRUTH, "invoice_number": None}
    kept = result(invoices=[extraction(invoice_number=None)])
    invented = result(invoices=[extraction(invoice_number="Z-9")])
    labels = [label(invoices=(truth,)), label("b.pdf", invoices=(truth,))]

    metrics, _ = compute(labels, {"a.pdf": kept, "b.pdf": invented})

    nulls = metrics["fields"]["nulls"]
    assert (nulls["labelled"], nulls["kept_null"], nulls["invented"]) == (2, 1, 1)
    assert nulls["null_correctness"] == nulls["hallucination_rate"] == 0.5


def test_validation_scores_and_review_decisions():
    labels = [label(rules=("R07",)), label("b.pdf")]
    results = {
        "a.pdf": result("needs_review", [extraction(rules=("R07", "R13"))]),
        "b.pdf": result("needs_review", [extraction(rules=("R12",))]),
    }

    metrics, _ = compute(labels, results)

    validation = metrics["validation"]
    assert validation["by_rule"]["R07"]["recall"] == 1.0
    assert validation["by_rule"]["R12"]["fp"] == 1
    assert validation["overall"]["precision"] == 0.5
    assert validation["documents_with_other_flags"] == {"R13": 1}
    assert validation["review_decision"]["should_review_and_did"] == 1
    assert validation["review_decision"]["should_be_done_but_review"] == 1


def test_accuracy_is_split_by_method():
    results = {"a.pdf": result(invoices=[extraction(model="rules", tax=None)])}

    metrics, _ = compute([label()], results)

    assert metrics["fields"]["by_method"] == {
        "rules": {"correct": 7, "total": 8, "accuracy": 0.875}
    }


def test_wrong_values_in_documents_marked_done_are_counted():
    wrong_line = extraction()
    wrong_line["line_items"][0]["quantity"] = None
    labels = [label(), label("b.pdf"), label("c.pdf"), label("d.pdf")]
    results = {
        "a.pdf": result(),
        "b.pdf": result(invoices=[extraction(invoice_number="A-l")]),
        "c.pdf": result(invoices=[wrong_line]),
        "d.pdf": result("needs_review", [extraction(total="1.00")]),
    }

    metrics, _ = compute(labels, results)

    silent = metrics["validation"]["done_with_errors"]
    assert (silent["documents"], silent["done_documents"]) == (2, 3)
    assert silent["files"] == ["b.pdf", "c.pdf"]


def test_every_wrong_line_is_listed_with_both_versions():
    wrong = extraction()
    wrong["line_items"][0]["quantity"] = None

    metrics, _ = compute([label()], {"a.pdf": result(invoices=[wrong])})

    assert metrics["mismatches"] == [
        {
            "file": "a.pdf",
            "kind": "line item",
            "expected": "Pen / 2 / 50.00 / 100.00",
            "actual": "pen / empty / 50 / 100.00",
        }
    ]
