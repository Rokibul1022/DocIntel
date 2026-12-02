"""Read queries that assemble API responses."""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date

from sqlalchemy import ColumnElement, Select, and_, case, exists, func, or_, select
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.orm import Session

from app.api.schemas import (
    CrossCheckOut,
    DocumentList,
    DocumentSummary,
    FieldOut,
    InvoiceOut,
    InvoiceSummary,
    IssueOut,
    LineItemOut,
    ResultResponse,
)
from app.core.errors import ApiError
from app.db.models import (
    CrossCheck,
    Document,
    DocumentStatus,
    Extraction,
    LineItem,
    ValidationError,
)
from app.extraction.types import FIELD_NAMES
from app.validation.decide import ALWAYS_REVIEW, WARNINGS_FOR_REVIEW, needs_review
from app.validation.rules import Severity

SUMMARY_COLUMNS = (
    "id",
    "filename",
    "file_type",
    "status",
    "progress",
    "error_code",
    "error",
    "page_count",
    "batch_id",
    "uploaded_at",
    "updated_at",
)


def get_document(db: Session, document_id: uuid.UUID) -> Document:
    document = db.get(Document, document_id)
    if document is None:
        raise ApiError(404, "NOT_FOUND", "No document with this id.")
    return document


@dataclass(frozen=True)
class DocumentFilters:
    status: DocumentStatus | None = None
    supplier: str | None = None
    invoice_number: str | None = None
    date_from: date | None = None
    date_to: date | None = None
    needs_review: bool | None = None

    def invoice_conditions(self) -> list[ColumnElement[bool]]:
        conditions: list[ColumnElement[bool]] = []
        if self.supplier:
            conditions.append(Extraction.supplier_name.icontains(self.supplier, autoescape=True))
        if self.invoice_number:
            conditions.append(
                Extraction.invoice_number.icontains(self.invoice_number, autoescape=True)
            )
        if self.date_from:
            conditions.append(Extraction.invoice_date >= self.date_from)
        if self.date_to:
            conditions.append(Extraction.invoice_date <= self.date_to)
        return conditions

    def apply(self, query: Select) -> Select:
        if self.status:
            query = query.where(Document.status == self.status)
        if self.needs_review is not None:
            review = Document.status == DocumentStatus.NEEDS_REVIEW
            query = query.where(review if self.needs_review else ~review)
        if conditions := self.invoice_conditions():
            # One invoice has to satisfy all the invoice filters together.
            query = query.where(
                exists().where(
                    and_(
                        Extraction.document_id == Document.id,
                        Extraction.is_current,
                        *conditions,
                    )
                )
            )
        return query


def summaries(
    db: Session, documents: Sequence[Document], filters: DocumentFilters | None = None
) -> list[DocumentSummary]:
    ids = [document.id for document in documents]
    current = and_(Extraction.document_id.in_(ids), Extraction.is_current)
    counts = dict(
        db.execute(
            select(Extraction.document_id, func.count())
            .where(current)
            .group_by(Extraction.document_id)
        ).all()
    )
    issue_rows = db.execute(
        select(Extraction.document_id, ValidationError.severity, func.count())
        .join(ValidationError, ValidationError.extraction_id == Extraction.id)
        .where(current)
        .group_by(Extraction.document_id, ValidationError.severity)
    ).all()
    issues = {(document_id, severity): count for document_id, severity, count in issue_rows}
    # Show the first invoice, or the first one matching the filters.
    conditions = filters.invoice_conditions() if filters else []
    previews = {
        extraction.document_id: extraction
        for extraction in db.scalars(
            select(Extraction)
            .where(current, *conditions)
            .order_by(Extraction.document_id, Extraction.invoice_index)
            .ext(distinct_on(Extraction.document_id))
        )
    }
    return [
        DocumentSummary(
            **{name: getattr(document, name) for name in SUMMARY_COLUMNS},
            invoice_count=counts.get(document.id, 0),
            error_count=issues.get((document.id, Severity.ERROR), 0),
            warning_count=issues.get((document.id, Severity.WARNING), 0),
            invoice=InvoiceSummary.model_validate(previews[document.id])
            if document.id in previews
            else None,
        )
        for document in documents
    ]


def list_documents(db: Session, filters: DocumentFilters, page: int, size: int) -> DocumentList:
    total = db.scalar(filters.apply(select(func.count()).select_from(Document)))
    documents = db.scalars(
        filters.apply(select(Document))
        .order_by(Document.uploaded_at.desc(), Document.id)
        .offset((page - 1) * size)
        .limit(size)
    ).all()
    return DocumentList(items=summaries(db, documents, filters), total=total, page=page, size=size)


def _review_ids(document_id: uuid.UUID) -> Select:
    """Ids of the document's invoices that need review (the same policy as `decide`)."""
    errors = func.count(case((ValidationError.severity == Severity.ERROR, 1)))
    warnings = func.count(case((ValidationError.severity == Severity.WARNING, 1)))
    always = func.count(case((ValidationError.rule.in_(ALWAYS_REVIEW), 1)))
    return (
        select(ValidationError.extraction_id)
        .join(Extraction, Extraction.id == ValidationError.extraction_id)
        .where(Extraction.document_id == document_id, Extraction.is_current)
        .group_by(ValidationError.extraction_id)
        .having(or_(errors > 0, always > 0, warnings >= WARNINGS_FOR_REVIEW))
    )


def invoices_out(db: Session, extractions: Sequence[Extraction]) -> list[InvoiceOut]:
    ids = [extraction.id for extraction in extractions]
    lines: dict[int, list[LineItem]] = {}
    for line in db.scalars(
        select(LineItem).where(LineItem.extraction_id.in_(ids)).order_by(LineItem.line_no)
    ):
        lines.setdefault(line.extraction_id, []).append(line)
    issues: dict[int, list[ValidationError]] = {}
    for issue in db.scalars(
        select(ValidationError)
        .where(ValidationError.extraction_id.in_(ids))
        .order_by(ValidationError.severity, ValidationError.rule, ValidationError.id)
    ):
        issues.setdefault(issue.extraction_id, []).append(issue)
    checks: dict[int, list[CrossCheckOut]] = {}
    rows = db.execute(
        select(CrossCheck, Document.filename)
        .outerjoin(Document, Document.id == CrossCheck.doc_b)
        .where(CrossCheck.extraction_a.in_(ids))
        .order_by(CrossCheck.id)
    ).all()
    for check, filename in rows:
        checks.setdefault(check.extraction_a, []).append(
            CrossCheckOut(
                other_document_id=check.doc_b,
                other_filename=filename,
                result=check.result,
                differences=check.differences or [],
            )
        )

    result = []
    for extraction in extractions:
        meta = extraction.field_meta or {}
        line_meta = meta.get("_line_items", [])
        found = issues.get(extraction.id, [])
        fields = {}
        for name in FIELD_NAMES:
            value = getattr(extraction, name)
            fields[name] = FieldOut(
                **{**meta.get(name, {}), "value": None if value is None else str(value)}
            )
        items = [
            LineItemOut(
                line_no=line.line_no,
                description=line.description,
                quantity=line.quantity,
                unit_price=line.unit_price,
                amount=line.amount,
                **(line_meta[line.line_no - 1] if line.line_no <= len(line_meta) else {}),
            )
            for line in lines.get(extraction.id, [])
        ]
        result.append(
            InvoiceOut(
                extraction_id=extraction.id,
                invoice_index=extraction.invoice_index,
                version=extraction.version,
                page_start=extraction.page_start,
                page_end=extraction.page_end,
                model=extraction.model,
                needs_review=needs_review(found),
                is_invoice=meta.get("_document", {}).get("is_invoice", True),
                fields=fields,
                line_items=items,
                validation_errors=[IssueOut.model_validate(issue) for issue in found],
                cross_checks=checks.get(extraction.id, []),
            )
        )
    return result


def get_result(
    db: Session,
    document: Document,
    page: int,
    size: int,
    invoice_index: int | None,
    review_only: bool,
) -> ResultResponse:
    current = and_(Extraction.document_id == document.id, Extraction.is_current)
    invoice_count = db.scalar(select(func.count()).select_from(Extraction).where(current))
    review = _review_ids(document.id)
    review_count = db.scalar(select(func.count()).select_from(review.subquery()))
    conditions = [current]
    if invoice_index is not None:
        conditions.append(Extraction.invoice_index == invoice_index)
    if review_only:
        conditions.append(Extraction.id.in_(review))
    total = db.scalar(select(func.count()).select_from(Extraction).where(*conditions))
    if invoice_index is not None and total == 0 and not review_only:
        raise ApiError(404, "NOT_FOUND", "The document has no invoice with this number.")
    extractions = db.scalars(
        select(Extraction)
        .where(*conditions)
        .order_by(Extraction.invoice_index)
        .offset((page - 1) * size)
        .limit(size)
    ).all()
    return ResultResponse(
        document_id=document.id,
        status=document.status,
        invoice_count=invoice_count,
        review_count=review_count,
        total=total,
        page=page,
        size=size,
        invoices=invoices_out(db, extractions),
    )
