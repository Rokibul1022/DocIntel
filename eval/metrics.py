"""Score extraction results against ground truth. Pure functions: no network, no files.

Definitions (also written into the evaluation report):

* A field is correct when both sides are null, amounts differ by at most 0.01, or the text is
  equal ignoring case and repeated spaces.
* Invoices in a file are paired by invoice number first, then in order. A labelled invoice with
  no pair counts all of its fields as wrong.
* A line item is correct when description, quantity, unit price and amount all match.
"""

import math
from collections import Counter, defaultdict
from collections.abc import Sequence
from decimal import Decimal, InvalidOperation
from typing import Any

FIELDS = (
    "invoice_number",
    "invoice_date",
    "supplier_name",
    "customer_name",
    "subtotal",
    "tax",
    "total",
    "currency",
)
MONEY_FIELDS = ("subtotal", "tax", "total")
TOLERANCE = Decimal("0.01")
# Rules that the dataset injects deliberately; other flags are reported separately.
DEFECT_RULES = ("R01", "R06", "R07", "R10", "R11", "R12", "R14")
ERROR_DEFECT_RULES = frozenset(DEFECT_RULES) - {"R12"}
PROCESSED = ("done", "needs_review")


def normalize(value: object) -> str:
    return " ".join(str(value).casefold().split())


def same_number(expected: object, actual: object) -> bool:
    try:
        return abs(Decimal(str(expected)) - Decimal(str(actual))) <= TOLERANCE
    except InvalidOperation:
        return False


def same_value(field: str, expected: object, actual: object) -> bool:
    if expected is None or actual is None:
        return expected is None and actual is None
    if field in MONEY_FIELDS:
        return same_number(expected, actual)
    return normalize(expected) == normalize(actual)


def match_invoices(
    truth: Sequence[dict], predicted: Sequence[dict]
) -> tuple[list[tuple[dict, dict | None]], list[dict]]:
    """Pair labelled and extracted invoices. Returns (pairs, unpaired extractions)."""
    remaining = list(predicted)
    pairs: list[tuple[dict, dict | None]] = [(item, None) for item in truth]
    for position, (item, _) in enumerate(pairs):
        number = item.get("invoice_number")
        if number is None:
            continue
        for candidate in remaining:
            found = candidate["fields"].get("invoice_number")
            if found is not None and normalize(found) == normalize(number):
                pairs[position] = (item, candidate)
                remaining.remove(candidate)
                break
    for position, (item, match) in enumerate(pairs):
        if match is None and remaining:
            pairs[position] = (item, remaining.pop(0))
    return pairs, remaining


def same_line(expected: dict, actual: dict) -> bool:
    if expected["description"] is None or actual.get("description") is None:
        return False
    if normalize(expected["description"]) != normalize(actual["description"]):
        return False
    return all(
        actual.get(key) is not None and same_number(expected[key], actual[key])
        for key in ("quantity", "unit_price", "amount")
    )


def same_amount(expected: dict, actual: dict) -> bool:
    return actual.get("amount") is not None and same_number(expected["amount"], actual["amount"])


def unmatched(
    truth: Sequence[dict], predicted: Sequence[dict], matches
) -> tuple[list[dict], list[dict]]:
    """Greedy one-to-one matching. Returns (labelled lines missed, extracted lines left)."""
    left = list(predicted)
    missed = []
    for expected in truth:
        for candidate in left:
            if matches(expected, candidate):
                left.remove(candidate)
                break
        else:
            missed.append(expected)
    return missed, left


def count_matches(truth: Sequence[dict], predicted: Sequence[dict], matches) -> int:
    return len(truth) - len(unmatched(truth, predicted, matches)[0])


def describe_line(line: dict | None) -> str:
    if line is None:
        return "no line"
    keys = ("description", "quantity", "unit_price", "amount")
    return " / ".join("empty" if line.get(key) is None else str(line[key]) for key in keys)


def ratio(numerator: int, denominator: int) -> float | None:
    return round(numerator / denominator, 4) if denominator else None


def precision_recall(tp: int, fp: int, fn: int) -> dict[str, Any]:
    precision, recall = ratio(tp, tp + fp), ratio(tp, tp + fn)
    f1 = ratio(2 * tp, 2 * tp + fp + fn)
    return {"tp": tp, "fp": fp, "fn": fn, "precision": precision, "recall": recall, "f1": f1}


def percentile(values: Sequence[float], percent: float) -> float:
    """Linear interpolation between the closest ranks."""
    ordered = sorted(values)
    position = (len(ordered) - 1) * percent / 100
    low, high = math.floor(position), math.ceil(position)
    return ordered[low] + (ordered[high] - ordered[low]) * (position - low)


def timing(values: Sequence[float]) -> dict[str, Any]:
    if not values:
        return {"documents": 0}
    return {
        "documents": len(values),
        "mean_s": round(sum(values) / len(values), 3),
        "p50_s": round(percentile(values, 50), 3),
        "p95_s": round(percentile(values, 95), 3),
        "max_s": round(max(values), 3),
    }


def outcome_of(result: dict) -> str:
    if result["status"] in PROCESSED:
        return "processed"
    if result["status"] == "rejected_at_upload":
        return "rejected_at_upload"
    return "failed"


class _FieldTally:
    def __init__(self) -> None:
        self.groups: dict[str, Counter] = defaultdict(Counter)

    def add(self, keys: Sequence[str], correct: bool) -> None:
        for key in keys:
            self.groups[key]["total"] += 1
            self.groups[key]["correct"] += correct

    def table(self, prefix: str) -> dict[str, dict]:
        return {
            key.removeprefix(prefix): {
                "correct": counts["correct"],
                "total": counts["total"],
                "accuracy": ratio(counts["correct"], counts["total"]),
            }
            for key, counts in self.groups.items()
            if key.startswith(prefix)
        }


def compute(labels: Sequence[dict], results: dict[str, dict]) -> tuple[dict, list[dict]]:
    """Return (metrics, one row per document). `results` is keyed by file name."""
    tally = _FieldTally()
    nulls: Counter = Counter()
    values: Counter = Counter()
    lines: Counter = Counter()
    amounts: Counter = Counter()
    rules: dict[str, Counter] = {rule: Counter() for rule in DEFECT_RULES}
    other_flags: Counter = Counter()
    review: Counter = Counter()
    outcomes: Counter = Counter()
    reasons: Counter = Counter()
    invoices: Counter = Counter()
    models: Counter = Counter()
    unverified = 0
    processing: dict[str, list[float]] = defaultdict(list)
    wall: dict[str, list[float]] = defaultdict(list)
    mismatches: list[dict] = []
    done_with_errors: list[str] = []
    rows: list[dict] = []

    for label in labels:
        name = label["file"]
        result = results[name]
        outcome = outcome_of(result)
        outcomes[outcome] += 1
        if outcome != "processed":
            reasons[result.get("error_code") or "UNKNOWN"] += 1
        expected_outcome = label["expected_status"]
        as_expected = outcome == expected_outcome and (
            expected_outcome == "processed"
            or result.get("error_code") == label["expected_error_code"]
        )
        outcomes["as_expected"] += as_expected
        if not as_expected:
            mismatches.append(
                {
                    "file": name,
                    "kind": "outcome",
                    "expected": label["expected_error_code"] or expected_outcome,
                    "actual": result.get("error_code") or outcome,
                }
            )

        extracted = result.get("invoices", [])
        found_rules = {rule for invoice in extracted for rule in invoice["rules"]}
        for invoice in extracted:
            models.update([invoice.get("model") or "unknown"])
            unverified += invoice.get("unverified", 0)
        row = {
            "file": name,
            "format": label["format"],
            "category": label["category"],
            "expected_outcome": expected_outcome,
            "outcome": outcome,
            "status": result["status"],
            "error_code": result.get("error_code") or "",
            "invoices_expected": len(label["invoices"]),
            "invoices_found": len(extracted),
            "fields_correct": 0,
            "fields_total": 0,
            "lines_correct": 0,
            "lines_expected": 0,
            "lines_found": 0,
            "rules_expected": " ".join(label["expected_rules"]),
            "rules_found": " ".join(sorted(found_rules)),
            "processing_s": result.get("processing_s"),
            "wall_s": result.get("wall_s"),
            "models": " ".join(sorted({i.get("model") or "unknown" for i in extracted})),
        }
        if result.get("processing_s") is not None and outcome == "processed":
            processing[label["format"]].append(result["processing_s"])
            wall[label["format"]].append(result["wall_s"])

        if expected_outcome == "processed":
            pairs, extra = match_invoices(label["invoices"], extracted)
            invoices["expected"] += len(label["invoices"])
            invoices["found"] += len(extracted)
            invoices["missing"] += sum(match is None for _, match in pairs)
            invoices["extra"] += len(extra)
            for truth, match in pairs:
                method = "none"
                if match is not None:
                    method = "rules" if match.get("model") == "rules" else "llm"
                for field in FIELDS:
                    expected = truth[field]
                    actual = match["fields"].get(field) if match else None
                    correct = match is not None and same_value(field, expected, actual)
                    keys = [
                        "all:all",
                        f"field:{field}",
                        f"format:{label['format']}",
                        f"method:{method}",
                    ]
                    if outcome == "processed":
                        keys.append("processed:processed")
                    tally.add(keys, correct)
                    row["fields_total"] += 1
                    row["fields_correct"] += correct
                    if expected is None:
                        nulls["labelled"] += 1
                        nulls["kept_null"] += match is not None and actual is None
                        nulls["invented"] += actual is not None
                    else:
                        values["labelled"] += 1
                        if actual is None:
                            values["left_empty"] += 1
                        elif correct:
                            values["correct"] += 1
                        else:
                            values["wrong"] += 1
                    if not correct:
                        mismatches.append(
                            {
                                "file": name,
                                "kind": field,
                                "expected": expected,
                                "actual": actual,
                            }
                        )
                predicted = match["line_items"] if match else []
                strict = count_matches(truth["line_items"], predicted, same_line)
                loose = count_matches(truth["line_items"], predicted, same_amount)
                for counter, hit in ((lines, strict), (amounts, loose)):
                    counter["tp"] += hit
                    counter["fn"] += len(truth["line_items"]) - hit
                    counter["fp"] += len(predicted) - hit
                missed, spare = unmatched(truth["line_items"], predicted, same_line)
                for position in range(max(len(missed), len(spare))):
                    mismatches.append(
                        {
                            "file": name,
                            "kind": "line item",
                            "expected": describe_line(
                                missed[position] if position < len(missed) else None
                            ),
                            "actual": describe_line(
                                spare[position] if position < len(spare) else None
                            ),
                        }
                    )
                row["lines_correct"] += strict
                row["lines_expected"] += len(truth["line_items"])
                row["lines_found"] += len(predicted)
            for item in extra:
                lines["fp"] += len(item["line_items"])
                amounts["fp"] += len(item["line_items"])
                row["lines_found"] += len(item["line_items"])

            expected_rules = set(label["expected_rules"])
            for rule in DEFECT_RULES:
                wanted, got = rule in expected_rules, rule in found_rules
                rules[rule]["tp"] += wanted and got
                rules[rule]["fn"] += wanted and not got
                rules[rule]["fp"] += got and not wanted
                if wanted != got:
                    mismatches.append(
                        {
                            "file": name,
                            "kind": f"rule {rule}",
                            "expected": "raised" if wanted else "not raised",
                            "actual": "raised" if got else "not raised",
                        }
                    )
            other_flags.update(found_rules - set(DEFECT_RULES))
            should_review = bool(expected_rules & ERROR_DEFECT_RULES)
            did_review = result["status"] != "done"
            review[(should_review, did_review)] += 1
        rows.append(row)
        # The dangerous case: nobody is asked to look, yet something is wrong.
        wrong_fields = row["fields_correct"] < row["fields_total"]
        wrong_lines = not (row["lines_correct"] == row["lines_expected"] == row["lines_found"])
        if result["status"] == "done" and (wrong_fields or wrong_lines):
            done_with_errors.append(name)

    total = len(labels)
    should_process = sum(label["expected_status"] == "processed" for label in labels)
    processed_expected = sum(
        row["expected_outcome"] == "processed" and row["outcome"] == "processed" for row in rows
    )
    rule_totals = Counter()
    for counts in rules.values():
        rule_totals.update(counts)
    metrics = {
        "documents": {
            "submitted": total,
            "processed": outcomes["processed"],
            "failed": outcomes["failed"],
            "rejected_at_upload": outcomes["rejected_at_upload"],
            "success_rate": ratio(outcomes["processed"], total),
            "failure_rate": ratio(total - outcomes["processed"], total),
            "failures_by_reason": dict(sorted(reasons.items())),
            "readable_documents": should_process,
            "readable_documents_processed": processed_expected,
            "success_rate_on_readable": ratio(processed_expected, should_process),
            "outcome_as_expected": outcomes["as_expected"],
            "outcome_as_expected_rate": ratio(outcomes["as_expected"], total),
        },
        "invoices": dict(invoices),
        "fields": {
            "overall": tally.table("all:").get("all"),
            "processed_documents_only": tally.table("processed:").get("processed"),
            "by_field": tally.table("field:"),
            "by_format": dict(sorted(tally.table("format:").items())),
            "by_method": tally.table("method:"),
            "values": dict(values),
            "nulls": {
                **{key: nulls[key] for key in ("labelled", "kept_null", "invented")},
                "null_correctness": ratio(nulls["kept_null"], nulls["labelled"]),
                "hallucination_rate": ratio(nulls["invented"], nulls["labelled"]),
            },
            "values_removed_by_evidence_check": unverified,
        },
        "line_items": {
            "all_four_values": precision_recall(lines["tp"], lines["fp"], lines["fn"]),
            "amount_only": precision_recall(amounts["tp"], amounts["fp"], amounts["fn"]),
        },
        "validation": {
            "by_rule": {
                rule: precision_recall(c["tp"], c["fp"], c["fn"]) for rule, c in rules.items()
            },
            "overall": precision_recall(rule_totals["tp"], rule_totals["fp"], rule_totals["fn"]),
            "documents_with_other_flags": dict(sorted(other_flags.items())),
            "done_with_errors": {
                "documents": len(done_with_errors),
                "done_documents": sum(row["status"] == "done" for row in rows),
                "files": done_with_errors,
            },
            "review_decision": {
                "should_review_and_did": review[(True, True)],
                "should_review_but_done": review[(True, False)],
                "should_be_done_and_was": review[(False, False)],
                "should_be_done_but_review": review[(False, True)],
            },
        },
        "timing": {
            "processing_by_format": {
                key: timing(values_) for key, values_ in sorted(processing.items())
            },
            "end_to_end_by_format": {key: timing(v) for key, v in sorted(wall.items())},
            "processing_all": timing([v for group in processing.values() for v in group]),
            "end_to_end_all": timing([v for group in wall.values() for v in group]),
        },
        "invoices_by_model": dict(sorted(models.items())),
        "mismatches": mismatches,
    }
    return metrics, rows
