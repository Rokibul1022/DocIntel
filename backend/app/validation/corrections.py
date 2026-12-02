"""Apply a reviewer's correction as a new version of an invoice, then re-validate."""

import json
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.db.models import Correction, CrossCheck, Document, Extraction, LineItem
from app.extraction.persist import save_invoice
from app.extraction.types import (
    CORRECTED,
    FIELD_NAMES,
    InvoiceResult,
    LineItemResult,
    ResolvedField,
)
from app.validation.duplicates import near_duplicates, same_number
from app.validation.service import computed_status, lock_document, revalidate
from app.workers.history import COMPLETED, add_history

MANUAL = "manual_correction"
LINE_KEYS = ("description", "quantity", "unit_price", "amount")


def _lines(session: Session, extraction: Extraction) -> list[LineItem]:
    return list(
        session.scalars(
            select(LineItem)
            .where(LineItem.extraction_id == extraction.id)
            .order_by(LineItem.line_no)
        )
    )


def _current_result(extraction: Extraction, lines: list[LineItem]) -> InvoiceResult:
    meta = extraction.field_meta or {}
    fields = {}
    for name in FIELD_NAMES:
        saved = meta.get(name, {})
        fields[name] = ResolvedField(
            value=getattr(extraction, name),
            confidence=saved.get("confidence", 0.0),
            evidence=saved.get("evidence"),
            page=saved.get("page"),
            note=saved.get("note"),
            flags=list(saved.get("flags", [])),
            rejected_value=saved.get("rejected_value"),
        )
    line_meta = meta.get("_line_items", [])
    items = []
    for position, line in enumerate(lines):
        saved = line_meta[position] if position < len(line_meta) else {}
        items.append(
            LineItemResult(
                **{key: getattr(line, key) for key in LINE_KEYS},
                confidence=saved.get("confidence", 0.0),
                evidence=saved.get("evidence"),
                page=saved.get("page"),
                flags=dict(saved.get("flags", {})),
            )
        )
    return InvoiceResult(
        invoice_index=extraction.invoice_index,
        page_start=extraction.page_start or 1,
        page_end=extraction.page_end or 1,
        fields=fields,
        line_items=items,
        credit_note=meta.get("_document", {}).get("credit_note", False),
        raw=extraction.raw_llm_json,
        model=extraction.model,
    )


def _text(value: Any) -> str | None:
    return None if value is None else str(value)


def _lines_text(lines: list[Any]) -> str:
    return json.dumps(
        [{key: _text(getattr(line, key)) for key in LINE_KEYS} for line in lines],
        ensure_ascii=False,
    )


def apply_correction(
    session: Session,
    document: Document,
    extraction: Extraction,
    changes: dict[str, Any],
    line_items: list[dict[str, Any]] | None,
    corrected_by: str,
    settings: Settings,
) -> tuple[Extraction, set[int]]:
    """Create the corrected version in the caller's transaction.

    Returns the new extraction and the ids of other invoices to re-validate afterwards.
    """
    lock_document(session, document.id)
    old_lines = _lines(session, extraction)
    related = {other.id for other, _ in same_number(session, extraction)}
    related |= {other.id for other, _ in near_duplicates(session, extraction)}
    related |= set(
        session.scalars(
            select(CrossCheck.extraction_b).where(
                CrossCheck.extraction_a == extraction.id, CrossCheck.extraction_b.is_not(None)
            )
        )
    )

    result = _current_result(extraction, old_lines)
    edits: list[tuple[str, str | None, str | None]] = []
    for name, value in changes.items():
        before = getattr(extraction, name)
        if before != value:
            edits.append((name, _text(before), _text(value)))
        # Submitting a value, changed or not, confirms it.
        result.fields[name] = ResolvedField(
            value=value, confidence=1.0, evidence=MANUAL, flags=[CORRECTED]
        )
    if line_items is not None:
        result.line_items = [
            LineItemResult(**item, confidence=1.0, evidence=MANUAL) for item in line_items
        ]
        before, after = _lines_text(old_lines), _lines_text(result.line_items)
        if before != after:
            edits.append(("line_items", before, after))

    new = save_invoice(session, document.id, result)
    session.add_all(
        Correction(
            extraction_id=new.id,
            field=name,
            old_value=old,
            new_value=value,
            corrected_by=corrected_by,
        )
        for name, old, value in edits
    )
    revalidate(session, extraction.id, settings)  # clears the old version's issues and links
    related |= revalidate(session, new.id, settings)
    add_history(
        session,
        document.id,
        "correction",
        COMPLETED,
        detail={"invoice_index": new.invoice_index, "fields": [name for name, _, _ in edits]},
    )
    session.flush()
    document.status = computed_status(session, document.id)
    return new, related - {new.id, extraction.id}
