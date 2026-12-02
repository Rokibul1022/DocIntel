import pytest
from metrics import compute
from report import build, percent
from test_metrics import label, result


@pytest.mark.parametrize(
    ("value", "shown"),
    [(1.0, "100.0%"), (0.9999, "99.9%"), (0.875, "87.5%"), (0.0, "0.0%"), (None, "n/a")],
)
def test_percent_never_rounds_up_to_perfect(value, shown):
    assert percent(value) == shown


def test_report_contains_the_results_and_the_failures():
    metrics, rows = compute(
        [label(), label("b.pdf")],
        {"a.pdf": result(), "b.pdf": result("failed", [], "CORRUPT_FILE")},
    )
    metrics["run"] = {
        "started_at": "start",
        "finished_at": "end",
        "dataset_seed": 1,
        "dataset_documents": 2,
        "environment": {"pace_seconds_per_model_invoice": 20.0},
    }

    text = build(metrics, rows, None, "## Analysis\n\nWritten notes.")

    assert "50.0% (1 / 2)" in text
    assert "| CORRUPT_FILE | 1 |" in text
    assert "synthetic" in text
    assert "Written notes." in text
    assert "## Stress tests" not in text
