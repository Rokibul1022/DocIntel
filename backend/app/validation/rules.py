"""Validation rules R01-R09 and R13, plus extraction flags. Pure functions: no I/O."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from enum import StrEnum
from typing import Any

from app.extraction.types import CONFLICTING, MONEY_FIELDS, PRECISION_LOST, UNPARSEABLE, UNVERIFIED
from app.extraction.values import ISO_4217


class Severity(StrEnum):
    ERROR = "error"
    WARNING = "warning"


@dataclass(frozen=True)
class Issue:
    rule: str
    severity: Severity
    field: str | None
    message: str


@dataclass(frozen=True)
class LineData:
    line_no: int
    description: str | None = None
    quantity: Decimal | None = None
    unit_price: Decimal | None = None
    amount: Decimal | None = None


@dataclass(frozen=True)
class InvoiceData:
    invoice_number: str | None = None
    invoice_date: date | None = None
    supplier_name: str | None = None
    customer_name: str | None = None
    subtotal: Decimal | None = None
    tax: Decimal | None = None
    total: Decimal | None = None
    currency: str | None = None
    lines: tuple[LineData, ...] = ()
    field_meta: Mapping[str, Any] = field(default_factory=dict)
    ocr_confidence: float | None = None  # lowest page confidence for this invoice

    def flags(self, name: str) -> list[str]:
        return self.field_meta.get(name, {}).get("flags", [])

    @property
    def document(self) -> Mapping[str, Any]:
        return self.field_meta.get("_document", {})


@dataclass(frozen=True)
class RuleConfig:
    today: date
    tolerance: Decimal = Decimal("0.01")
    line_sum_ratio: Decimal = Decimal("0.005")
    max_tax_rate: Decimal = Decimal("0.30")
    min_date: date = date(2000, 1, 1)
    max_future_days: int = 30
    min_ocr_confidence: float = 60.0
    min_llm_confidence: float = 0.6


Rule = Callable[[InvoiceData, RuleConfig], list[Issue]]


def error(rule: str, name: str | None, message: str) -> Issue:
    return Issue(rule, Severity.ERROR, name, message)


def warning(rule: str, name: str | None, message: str) -> Issue:
    return Issue(rule, Severity.WARNING, name, message)


def _label(name: str) -> str:
    return name.replace("_", " ").capitalize()


def r01_required(data: InvoiceData, _: RuleConfig) -> list[Issue]:
    names = ("invoice_number", "invoice_date", "supplier_name", "total")
    return [
        error("R01", name, f"{_label(name)} is missing.")
        for name in names
        if getattr(data, name) is None
    ]


def r02_recommended(data: InvoiceData, _: RuleConfig) -> list[Issue]:
    return [
        warning("R02", name, f"{_label(name)} is missing.")
        for name in ("customer_name", "currency", "tax")
        if getattr(data, name) is None
    ]


def _line_values(data: InvoiceData):
    for line in data.lines:
        for name in ("quantity", "unit_price", "amount"):
            yield f"line_items[{line.line_no}].{name}", getattr(line, name)


def r03_numbers(data: InvoiceData, _: RuleConfig) -> list[Issue]:
    issues = [
        error("R03", name, f"{_label(name)} is not a readable number.")
        for name in MONEY_FIELDS
        if UNPARSEABLE in data.flags(name)
    ]
    for number, meta in enumerate(data.field_meta.get("_line_items", []), start=1):
        issues += [
            error("R03", f"line_items[{number}].{name}", "The value is not a readable number.")
            for name, flags in meta.get("flags", {}).items()
            if UNPARSEABLE in flags
        ]
    if data.document.get("credit_note"):
        return issues  # negative amounts are expected on a credit note
    values = [(name, getattr(data, name)) for name in MONEY_FIELDS]
    issues += [
        error("R03", name, "Negative value on a document that is not a credit note.")
        for name, value in [*values, *_line_values(data)]
        if value is not None and value < 0
    ]
    return issues


def r04_date(data: InvoiceData, config: RuleConfig) -> list[Issue]:
    if UNPARSEABLE in data.flags("invoice_date"):
        return [error("R04", "invoice_date", "The invoice date is not a valid date.")]
    if data.invoice_date is None:
        return []
    latest = config.today + timedelta(days=config.max_future_days)
    if data.invoice_date > latest:
        return [error("R04", "invoice_date", "The invoice date is too far in the future.")]
    if data.invoice_date < config.min_date:
        return [error("R04", "invoice_date", f"The invoice date is before {config.min_date}.")]
    return []


def r05_currency(data: InvoiceData, _: RuleConfig) -> list[Issue]:
    if data.currency is not None and data.currency not in ISO_4217:
        return [warning("R05", "currency", f"{data.currency} is not an ISO 4217 currency code.")]
    return []


def r06_line_sum(data: InvoiceData, config: RuleConfig) -> list[Issue]:
    amounts = [line.amount for line in data.lines]
    if data.subtotal is None or not amounts or any(amount is None for amount in amounts):
        return []
    total = sum(amounts, Decimal(0))
    allowed = max(config.tolerance * len(amounts), config.line_sum_ratio * abs(data.subtotal))
    if abs(total - data.subtotal) > allowed:
        return [
            error("R06", "subtotal", f"Line items add up to {total}, subtotal is {data.subtotal}.")
        ]
    return []


def r07_total(data: InvoiceData, config: RuleConfig) -> list[Issue]:
    if data.subtotal is None or data.tax is None or data.total is None:
        return []
    expected = data.subtotal + data.tax
    if abs(expected - data.total) > config.tolerance:
        return [error("R07", "total", f"Subtotal plus tax is {expected}, total is {data.total}.")]
    return []


def r08_line_math(data: InvoiceData, config: RuleConfig) -> list[Issue]:
    issues = []
    for line in data.lines:
        if line.quantity is None or line.unit_price is None or line.amount is None:
            continue
        product = line.quantity * line.unit_price
        if abs(product - line.amount) > config.tolerance:
            issues.append(
                warning(
                    "R08",
                    f"line_items[{line.line_no}].amount",
                    f"Line {line.line_no}: quantity x unit price is {product:.2f}, "
                    f"amount is {line.amount}.",
                )
            )
    return issues


def r09_tax_rate(data: InvoiceData, config: RuleConfig) -> list[Issue]:
    if data.tax is None or not data.subtotal:
        return []
    rate = data.tax / data.subtotal
    if not 0 <= rate <= config.max_tax_rate:
        return [warning("R09", "tax", f"The tax rate of {rate * 100:.1f}% is outside 0-30%.")]
    return []


def r13_confidence(data: InvoiceData, config: RuleConfig) -> list[Issue]:
    issues = []
    if data.ocr_confidence is not None and data.ocr_confidence < config.min_ocr_confidence:
        issues.append(
            warning("R13", None, f"Low scan quality: OCR confidence {data.ocr_confidence:.0f}%.")
        )
    for name, meta in data.field_meta.items():
        if name.startswith("_") or getattr(data, name, None) is None:
            continue
        confidence = meta.get("confidence", 1.0)
        if confidence < config.min_llm_confidence:
            issues.append(warning("R13", name, f"{_label(name)} was read with low confidence."))
    return issues


def extraction_flags(data: InvoiceData, _: RuleConfig) -> list[Issue]:
    """Turn the flags set during extraction into reviewable issues."""
    kinds = {
        UNVERIFIED: ("UNVERIFIED", "could not be found in the document text and was removed"),
        CONFLICTING: ("CONFLICT", "had conflicting values"),
        PRECISION_LOST: ("PRECISION", "had more decimal places than can be stored"),
    }
    located = [
        (name, flag)
        for name, meta in data.field_meta.items()
        if not name.startswith("_")
        for flag in meta.get("flags", [])
    ]
    located += [
        (f"line_items[{number}].{name}", flag)
        for number, meta in enumerate(data.field_meta.get("_line_items", []), start=1)
        for name, flags in meta.get("flags", {}).items()
        for flag in flags
    ]
    return [
        warning(kinds[flag][0], name, f"{_label(name)} {kinds[flag][1]}.")
        for name, flag in located
        if flag in kinds
    ]


RULES: tuple[Rule, ...] = (
    r01_required,
    r02_recommended,
    r03_numbers,
    r04_date,
    r05_currency,
    r06_line_sum,
    r07_total,
    r08_line_math,
    r09_tax_rate,
    r13_confidence,
    extraction_flags,
)


def run_rules(data: InvoiceData, config: RuleConfig) -> list[Issue]:
    document = data.document
    if document.get("error"):
        return [error("EXTRACTION_FAILED", None, f"Extraction failed ({document['error']}).")]
    if document.get("is_invoice") is False:
        return [error("NOT_INVOICE", None, "This does not look like an invoice.")]
    issues = [issue for rule in RULES for issue in rule(data, config)]
    if document.get("multiple_invoices_detected"):
        issues.append(
            error(
                "MULTIPLE_INVOICES",
                None,
                "These pages may hold more than one invoice; only the first was extracted.",
            )
        )
    return issues
