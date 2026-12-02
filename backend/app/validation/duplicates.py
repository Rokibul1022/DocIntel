"""Duplicate detection (R10-R12) and the queries that find related invoices."""

from collections.abc import Sequence

from sqlalchemy import Select, func, literal_column, select
from sqlalchemy.orm import Session

from app.db.models import Document, DocumentStatus, Extraction
from app.extraction.values import normalize_key
from app.validation.rules import Issue, error, warning

SPREADSHEET_TYPES = frozenset({"xlsx", "xls", "csv"})
MAX_MATCHES = 20
Match = tuple[Extraction, Document]


def family(file_type: str) -> str:
    return "sheet" if file_type in SPREADSHEET_TYPES else "document"


def number_key(column):
    """SQL form of normalize_key, matching the expression index on extractions."""
    pattern, empty, flags = (literal_column(f"'{v}'") for v in ("[^[:alnum:]]", "", "g"))
    return func.lower(func.regexp_replace(column, pattern, empty, flags))


def current_invoices(extraction: Extraction) -> Select:
    """Other current invoices belonging to documents that did not fail."""
    return (
        select(Extraction, Document)
        .join(Document, Document.id == Extraction.document_id)
        .where(
            Extraction.is_current,
            Extraction.id != extraction.id,
            Document.status != DocumentStatus.FAILED,
        )
        .order_by(Document.uploaded_at, Extraction.invoice_index)
    )


def same_supplier(a: str | None, b: str | None) -> bool:
    return normalize_key(a) == normalize_key(b)


def same_number(session: Session, extraction: Extraction) -> list[Match]:
    """Invoices with the same number, from the same supplier when both name one."""
    key = normalize_key(extraction.invoice_number)
    if not key:
        return []
    query = current_invoices(extraction).where(number_key(Extraction.invoice_number) == key)
    return [
        (other, document)
        for other, document in session.execute(query).all()
        if not extraction.supplier_name
        or not other.supplier_name
        or same_supplier(extraction.supplier_name, other.supplier_name)
    ]


def same_file(session: Session, document: Document) -> Sequence[Document]:
    return session.scalars(
        select(Document)
        .where(
            Document.sha256 == document.sha256,
            Document.id != document.id,
            Document.status != DocumentStatus.FAILED,
        )
        .order_by(Document.uploaded_at)
        .limit(MAX_MATCHES)
    ).all()


def near_duplicates(session: Session, extraction: Extraction) -> list[Match]:
    """Same supplier, total and date but a different invoice number."""
    supplier = normalize_key(extraction.supplier_name)
    if not supplier or extraction.total is None or extraction.invoice_date is None:
        return []
    query = current_invoices(extraction).where(
        Extraction.total == extraction.total,
        Extraction.invoice_date == extraction.invoice_date,
        number_key(Extraction.supplier_name) == supplier,
    )
    key = normalize_key(extraction.invoice_number)
    return [
        (other, document)
        for other, document in session.execute(query.limit(MAX_MATCHES)).all()
        if normalize_key(other.invoice_number) != key
    ]


def duplicate_issues(
    extraction: Extraction,
    document: Document,
    numbered: list[Match],
    files: Sequence[Document],
    near: list[Match],
) -> list[Issue]:
    issues: list[Issue] = []
    # A spreadsheet that repeats a PDF's invoice is for cross-checking, not a duplicate.
    copies = [
        (other, owner)
        for other, owner in numbered
        if family(owner.file_type) == family(document.file_type)
        and extraction.supplier_name
        and same_supplier(extraction.supplier_name, other.supplier_name)
    ]
    if copies:
        names = ", ".join(dict.fromkeys(owner.filename for _, owner in copies[:3]))
        issues.append(
            error("R10", "invoice_number", f"Same supplier and invoice number also in: {names}.")
        )
    if files:
        names = ", ".join(dict.fromkeys(other.filename for other in files[:3]))
        issues.append(error("R11", None, f"This exact file was also uploaded as: {names}."))
    if near:
        numbers = ", ".join(str(other.invoice_number or "no number") for other, _ in near[:3])
        issues.append(warning("R12", None, f"Same supplier, total and date as invoice: {numbers}."))
    return issues
