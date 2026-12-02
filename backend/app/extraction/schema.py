"""Pydantic models for LLM output. Anything that does not fit is rejected."""

from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field, field_validator

Scalar = str | int | Decimal | None
NULL_WORDS = frozenset({"", "null", "none", "n/a", "na", "unknown", "not found", "-"})


class _Model(BaseModel):
    model_config = ConfigDict(extra="ignore")


def _blank_to_none(value: object) -> object:
    if isinstance(value, str) and value.strip().casefold() in NULL_WORDS:
        return None
    return value


def _clamp(value: object) -> object:
    if value is None:
        return 0.0
    if isinstance(value, int | float | Decimal):
        return min(max(float(value), 0.0), 1.0)
    return value


class LLMField(_Model):
    value: Scalar
    confidence: float = 0.0
    evidence: str | None = None
    page: int | None = None
    note: str | None = None

    _blank = field_validator("value", "evidence", "page", "note", mode="before")(_blank_to_none)
    _bounded = field_validator("confidence", mode="before")(_clamp)


class LLMCell(_Model):
    value: Scalar = None
    evidence: str | None = None

    _blank = field_validator("value", "evidence", mode="before")(_blank_to_none)


def _as_cell(value: object) -> object:
    """Accept a bare value ("quantity": 4) as well as {"value": 4}."""
    if isinstance(value, dict | LLMCell):
        return value
    return {"value": value}


class LLMLineItem(_Model):
    description: LLMCell = Field(default_factory=LLMCell)
    quantity: LLMCell = Field(default_factory=LLMCell)
    unit_price: LLMCell = Field(default_factory=LLMCell)
    amount: LLMCell = Field(default_factory=LLMCell)
    confidence: float = 0.0

    _cells = field_validator("description", "quantity", "unit_price", "amount", mode="before")(
        _as_cell
    )
    _bounded = field_validator("confidence", mode="before")(_clamp)


class HeaderPass(_Model):
    document_is_invoice: bool = True
    multiple_invoices_detected: bool = False
    invoice_number: LLMField
    invoice_date: LLMField
    supplier_name: LLMField
    customer_name: LLMField
    currency: LLMField


class TotalsPass(_Model):
    subtotal: LLMField
    tax: LLMField
    total: LLMField
    currency: LLMField


class LineItemsPass(_Model):
    line_items: list[LLMLineItem]


class FullPass(HeaderPass, TotalsPass, LineItemsPass):
    """Every field in one request, used for short invoices."""


class HeaderMapping(_Model):
    mapping: dict[str, str]
