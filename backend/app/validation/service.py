"""Load invoices, run every rule, store the issues and update document status."""

import uuid
from collections.abc import Iterable
from datetime import UTC, datetime

from sqlalchemy import delete, func, literal_column, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings
from app.db.models import (
    CrossCheck,
    Document,
    DocumentPage,
    DocumentStatus,
    Extraction,
    LineItem,
    ProcessingHistory,
    ValidationError,
)
from app.extraction.values import normalize_key
from app.validation import crossverify, duplicates
from app.validation.decide import status_for
from app.validation.rules import InvoiceData, Issue, LineData, RuleConfig, run_rules

SessionFactory = sessionmaker[Session]
VALIDATION_LOCK_SPACE = 7001
REVIEWABLE = (DocumentStatus.DONE, DocumentStatus.NEEDS_REVIEW)
# Ingest and index warnings that mean data may be missing.
REVIEW_WARNINGS = ("rows_truncated", "unassigned_values", "index_failed")


def rule_config(settings: Settings) -> RuleConfig:
    return RuleConfig(
        today=datetime.now(UTC).date(),
        tolerance=settings.amount_tolerance,
        line_sum_ratio=settings.line_sum_tolerance_ratio,
        max_tax_rate=settings.max_tax_rate,
        min_date=settings.min_invoice_date,
        max_future_days=settings.max_future_days,
        min_ocr_confidence=settings.ocr_min_confidence,
        min_llm_confidence=settings.min_llm_confidence,
    )


def lock_document(session: Session, document_id: uuid.UUID) -> None:
    """Serialize issue and status changes for one document until the transaction ends."""
    session.execute(
        select(
            func.pg_advisory_xact_lock(
                literal_column(str(VALIDATION_LOCK_SPACE)), func.hashtext(str(document_id))
            )
        )
    )


def load_data(session: Session, extraction: Extraction) -> InvoiceData:
    lines = session.scalars(
        select(LineItem).where(LineItem.extraction_id == extraction.id).order_by(LineItem.line_no)
    )
    ocr = None
    if extraction.page_start is not None:
        ocr = session.scalar(
            select(func.min(DocumentPage.ocr_confidence)).where(
                DocumentPage.document_id == extraction.document_id,
                DocumentPage.page_no.between(extraction.page_start, extraction.page_end),
            )
        )
    return InvoiceData(
        invoice_number=extraction.invoice_number,
        invoice_date=extraction.invoice_date,
        supplier_name=extraction.supplier_name,
        customer_name=extraction.customer_name,
        subtotal=extraction.subtotal,
        tax=extraction.tax,
        total=extraction.total,
        currency=extraction.currency,
        lines=tuple(
            LineData(line.line_no, line.description, line.quantity, line.unit_price, line.amount)
            for line in lines
        ),
        field_meta=extraction.field_meta or {},
        ocr_confidence=ocr,
    )


def revalidate(session: Session, extraction_id: int, settings: Settings) -> set[int]:
    """Recompute one invoice's issues and cross-checks.

    Returns the ids of related invoices, whose results may have changed as well.
    """
    extraction = session.get(Extraction, extraction_id)
    if extraction is None:
        return set()
    lock_document(session, extraction.document_id)
    session.refresh(extraction)
    previous = set(
        session.scalars(
            select(CrossCheck.extraction_b).where(
                CrossCheck.extraction_a == extraction_id, CrossCheck.extraction_b.is_not(None)
            )
        )
    )
    session.execute(delete(CrossCheck).where(CrossCheck.extraction_a == extraction_id))
    session.execute(delete(ValidationError).where(ValidationError.extraction_id == extraction_id))
    if not extraction.is_current:
        return previous

    document = session.get_one(Document, extraction.document_id)
    config = rule_config(settings)
    data = load_data(session, extraction)
    numbered = duplicates.same_number(session, extraction)
    files = duplicates.same_file(session, document)
    near = duplicates.near_duplicates(session, extraction)
    issues: list[Issue] = run_rules(data, config)
    issues += duplicates.duplicate_issues(extraction, document, numbered, files, near)
    related = previous | {other.id for other, _ in numbered + near}

    if key := normalize_key(extraction.invoice_number):
        counterparts = [pair for pair in numbered if pair[1].id != document.id]
        for other, owner in counterparts:
            differences = crossverify.compare(data, load_data(session, other), config.tolerance)
            if differences:
                issues.append(crossverify.mismatch_issue(owner.filename, differences))
            session.add(
                CrossCheck(
                    doc_a=document.id,
                    doc_b=owner.id,
                    extraction_a=extraction.id,
                    extraction_b=other.id,
                    match_key=key,
                    result=crossverify.MISMATCH if differences else crossverify.MATCH,
                    differences=differences,
                )
            )
        if not counterparts:
            session.add(
                CrossCheck(
                    doc_a=document.id,
                    extraction_a=extraction.id,
                    match_key=key,
                    result=crossverify.NO_COUNTERPART,
                    differences=[],
                )
            )

    for other_file in files:
        related |= set(
            session.scalars(
                select(Extraction.id).where(
                    Extraction.document_id == other_file.id, Extraction.is_current
                )
            )
        )
    session.add_all(
        ValidationError(
            extraction_id=extraction.id,
            rule=issue.rule,
            severity=issue.severity,
            field=issue.field,
            message=issue.message,
        )
        for issue in issues
    )
    session.flush()
    return related - {extraction_id}


def document_warnings(session: Session, document_id: uuid.UUID) -> list[str]:
    """Review-worthy warnings recorded since the document was last queued from scratch."""
    history = session.scalars(
        select(ProcessingHistory)
        .where(ProcessingHistory.document_id == document_id)
        .order_by(ProcessingHistory.id.desc())
    )
    found: list[str] = []
    for entry in history:
        detail = entry.detail or {}
        found += [w for w in detail.get("warnings", []) if w.startswith(REVIEW_WARNINGS)]
        if entry.status == "queued" and not detail.get("resume"):
            break
    return found


def computed_status(session: Session, document_id: uuid.UUID) -> str:
    extractions = session.scalars(
        select(Extraction.id).where(Extraction.document_id == document_id, Extraction.is_current)
    ).all()
    rows = session.scalars(
        select(ValidationError).where(ValidationError.extraction_id.in_(extractions))
    ).all()
    grouped = [[row for row in rows if row.extraction_id == eid] for eid in extractions]
    return status_for(grouped, document_warnings(session, document_id))


def refresh_status(session: Session, document_id: uuid.UUID) -> None:
    """Update the status of an already finished document after its issues changed."""
    lock_document(session, document_id)
    document = session.get(Document, document_id)
    if document is None or document.status not in REVIEWABLE:
        return
    document.status = computed_status(session, document_id)


def revalidate_and_refresh(
    sessions: SessionFactory, extraction_ids: Iterable[int], settings: Settings
) -> None:
    """Revalidate each invoice in its own transaction (one document lock at a time)."""
    for extraction_id in sorted(set(extraction_ids)):
        with sessions.begin() as session:
            revalidate(session, extraction_id, settings)
            extraction = session.get(Extraction, extraction_id)
            if extraction is not None:
                refresh_status(session, extraction.document_id)


def validate_document(
    sessions: SessionFactory, document_id: uuid.UUID, settings: Settings
) -> dict[str, int]:
    """Validate every invoice of a document, then the related invoices elsewhere."""
    with sessions() as session:
        own = session.scalars(
            select(Extraction.id)
            .where(Extraction.document_id == document_id, Extraction.is_current)
            .order_by(Extraction.invoice_index)
        ).all()
    related: set[int] = set()
    for extraction_id in own:
        with sessions.begin() as session:
            related |= revalidate(session, extraction_id, settings)
    others = related - set(own)
    revalidate_and_refresh(sessions, others, settings)
    with sessions() as session:
        issues = session.scalar(
            select(func.count())
            .select_from(ValidationError)
            .where(ValidationError.extraction_id.in_(own))
        )
    return {"invoices": len(own), "issues": issues, "related_updated": len(others)}
