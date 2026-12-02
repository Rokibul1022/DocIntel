"""Domain objects produced by extraction."""

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any

HEADER_FIELDS = ("invoice_number", "invoice_date", "supplier_name", "customer_name")
TOTAL_FIELDS = ("subtotal", "tax", "total", "currency")
FIELD_NAMES = HEADER_FIELDS + TOTAL_FIELDS
MONEY_FIELDS = ("subtotal", "tax", "total")
LINE_NUMBER_FIELDS = ("quantity", "unit_price", "amount")

# Flags recorded in field_meta.
UNVERIFIED = "unverified_value"
UNPARSEABLE = "unparseable_value"
CONFLICTING = "conflicting_values"
AMBIGUOUS_DATE = "ambiguous_date"
PRECISION_LOST = "precision_lost"
CORRECTED = "manual_correction"

EVIDENCE_CHARS = 120

FieldValue = str | date | Decimal | None


@dataclass(frozen=True)
class SourcePage:
    page_no: int
    text: str
    ocr_confidence: float | None = None
    sheet_name: str | None = None
    method: str = "pdf_text"


@dataclass
class ResolvedField:
    value: FieldValue = None
    confidence: float = 0.0
    evidence: str | None = None
    page: int | None = None
    note: str | None = None
    flags: list[str] = field(default_factory=list)
    rejected_value: str | None = None

    def meta(self) -> dict[str, Any]:
        return {
            "confidence": round(self.confidence, 3),
            "evidence": self.evidence,
            "page": self.page,
            "note": self.note,
            "flags": self.flags,
            "rejected_value": self.rejected_value,
        }


@dataclass
class LineItemResult:
    description: str | None = None
    quantity: Decimal | None = None
    unit_price: Decimal | None = None
    amount: Decimal | None = None
    confidence: float = 0.0
    evidence: str | None = None
    page: int | None = None
    flags: dict[str, list[str]] = field(default_factory=dict)  # sub-field -> flags

    @property
    def is_empty(self) -> bool:
        values = (self.description, self.quantity, self.unit_price, self.amount)
        return all(value is None for value in values) and not self.flags

    def meta(self) -> dict[str, Any]:
        return {
            "confidence": round(self.confidence, 3),
            "evidence": self.evidence,
            "page": self.page,
            "flags": self.flags,
        }


@dataclass
class InvoiceResult:
    invoice_index: int
    page_start: int
    page_end: int
    fields: dict[str, ResolvedField]
    line_items: list[LineItemResult] = field(default_factory=list)
    is_invoice: bool = True
    multiple_invoices: bool = False
    credit_note: bool = False
    error: str | None = None  # reason code when extraction of this invoice failed
    raw: dict[str, Any] | None = None
    model: str | None = None


def empty_fields() -> dict[str, ResolvedField]:
    return {name: ResolvedField() for name in FIELD_NAMES}
