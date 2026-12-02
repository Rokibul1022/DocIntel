"""Store extraction results as versioned rows."""

import uuid
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.db.models import Extraction, LineItem
from app.extraction.types import (
    LINE_NUMBER_FIELDS,
    MONEY_FIELDS,
    PRECISION_LOST,
    UNPARSEABLE,
    InvoiceResult,
    ResolvedField,
)

MONEY_PLACES = Decimal("0.01")
RATE_PLACES = Decimal("0.0001")
MONEY_LIMIT = Decimal(10) ** 16  # NUMERIC(18,2)
RATE_LIMIT = Decimal(10) ** 14  # NUMERIC(18,4)
PLACES = {"quantity": RATE_PLACES, "unit_price": RATE_PLACES, "amount": MONEY_PLACES}


def fit_number(value: Decimal, places: Decimal) -> tuple[Decimal | None, str | None]:
    """Fit a number to its column. Returns (stored value, flag if it changed)."""
    limit = MONEY_LIMIT if places == MONEY_PLACES else RATE_LIMIT
    if not value.is_finite() or abs(value) >= limit:
        return None, UNPARSEABLE
    stored = value.quantize(places, rounding=ROUND_HALF_UP)
    return stored, PRECISION_LOST if stored != value else None


def _column_value(name: str, field: ResolvedField) -> Any:
    if name not in MONEY_FIELDS or field.value is None:
        return field.value
    stored, flag = fit_number(field.value, MONEY_PLACES)
    if flag:
        field.flags.append(flag)
        field.rejected_value = str(field.value)
    return stored


def next_version(session: Session, document_id: uuid.UUID, invoice_index: int) -> int:
    latest = session.scalar(
        select(func.max(Extraction.version)).where(
            Extraction.document_id == document_id, Extraction.invoice_index == invoice_index
        )
    )
    return (latest or 0) + 1


def save_invoice(session: Session, document_id: uuid.UUID, result: InvoiceResult) -> Extraction:
    """Insert a new current version for this invoice, keeping earlier versions."""
    version = next_version(session, document_id, result.invoice_index)
    session.execute(
        update(Extraction)
        .where(
            Extraction.document_id == document_id,
            Extraction.invoice_index == result.invoice_index,
            Extraction.is_current,
        )
        .values(is_current=False)
    )
    columns = {name: _column_value(name, field) for name, field in result.fields.items()}

    lines: list[LineItem] = []
    line_meta: list[dict[str, Any]] = []
    for number, item in enumerate(result.line_items, start=1):
        numbers: dict[str, Decimal | None] = {}
        for name in LINE_NUMBER_FIELDS:
            value = getattr(item, name)
            numbers[name] = None
            if value is not None:
                numbers[name], flag = fit_number(value, PLACES[name])
                if flag:
                    item.flags.setdefault(name, []).append(flag)
        lines.append(LineItem(line_no=number, description=item.description, **numbers))
        line_meta.append(item.meta())

    meta: dict[str, Any] = {name: field.meta() for name, field in result.fields.items()}
    meta["_document"] = {
        "is_invoice": result.is_invoice,
        "multiple_invoices_detected": result.multiple_invoices,
        "credit_note": result.credit_note,
        "error": result.error,
    }
    meta["_line_items"] = line_meta

    extraction = Extraction(
        document_id=document_id,
        version=version,
        invoice_index=result.invoice_index,
        page_start=result.page_start,
        page_end=result.page_end,
        field_meta=meta,
        raw_llm_json=result.raw,
        model=result.model,
        is_current=True,
        **columns,
    )
    session.add(extraction)
    session.flush()
    for line in lines:
        line.extraction_id = extraction.id
    session.add_all(lines)
    return extraction
