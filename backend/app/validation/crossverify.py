"""PDF-PDF and PDF-Excel cross-verification (R14)."""

from decimal import Decimal
from typing import Any

from app.validation.rules import InvoiceData, Issue, error

MONEY = ("subtotal", "tax", "total")
MATCH = "match"
MISMATCH = "mismatch"
NO_COUNTERPART = "no_counterpart"

Difference = dict[str, Any]


def _difference(name: str, mine: object, theirs: object) -> Difference:
    return {"field": name, "this": str(mine), "other": str(theirs)}


def compare(mine: InvoiceData, theirs: InvoiceData, tolerance: Decimal) -> list[Difference]:
    """Compare two records of one invoice. A value missing on either side is not compared."""
    differences = []
    for name in MONEY:
        a, b = getattr(mine, name), getattr(theirs, name)
        if a is not None and b is not None and abs(a - b) > tolerance:
            differences.append(_difference(name, a, b))
    for name in ("invoice_date", "currency"):
        a, b = getattr(mine, name), getattr(theirs, name)
        if a is not None and b is not None and a != b:
            differences.append(_difference(name, a, b))
    if mine.lines and theirs.lines:
        if len(mine.lines) != len(theirs.lines):
            differences.append(_difference("line_count", len(mine.lines), len(theirs.lines)))
        else:
            ours = sorted(line.amount for line in mine.lines if line.amount is not None)
            other = sorted(line.amount for line in theirs.lines if line.amount is not None)
            if len(ours) == len(other) and any(
                abs(a - b) > tolerance for a, b in zip(ours, other, strict=True)
            ):
                differences.append(
                    _difference(
                        "line_amounts",
                        ", ".join(map(str, ours)),
                        ", ".join(map(str, other)),
                    )
                )
    return differences


def mismatch_issue(filename: str, differences: list[Difference]) -> Issue:
    parts = "; ".join(
        f"{d['field'].replace('_', ' ')} {d['this']} here, {d['other']} there" for d in differences
    )
    return error("R14", differences[0]["field"], f"Differs from {filename}: {parts}."[:500])
