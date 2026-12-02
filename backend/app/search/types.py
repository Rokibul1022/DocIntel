"""Search inputs, results and the filters shared by keyword and semantic search."""

import uuid
from dataclasses import dataclass
from datetime import date

from sqlalchemy import ColumnElement, and_, exists

from app.db.models import Document, DocumentStatus, Extraction

SEARCHABLE = (DocumentStatus.DONE, DocumentStatus.NEEDS_REVIEW)


@dataclass(frozen=True)
class SearchFilters:
    supplier: str | None = None
    date_from: date | None = None
    date_to: date | None = None

    def conditions(self) -> list[ColumnElement[bool]]:
        conditions: list[ColumnElement[bool]] = []
        if self.supplier:
            conditions.append(Extraction.supplier_name.icontains(self.supplier, autoescape=True))
        if self.date_from:
            conditions.append(Extraction.invoice_date >= self.date_from)
        if self.date_to:
            conditions.append(Extraction.invoice_date <= self.date_to)
        return conditions

    def on_page(self, document_id, page_no) -> list[ColumnElement[bool]]:
        """Require a matching invoice on that page, if any filter is set."""
        conditions = self.conditions()
        if not conditions:
            return []
        return [
            exists().where(
                and_(
                    Extraction.document_id == document_id,
                    Extraction.is_current,
                    Extraction.page_start <= page_no,
                    Extraction.page_end >= page_no,
                    *conditions,
                )
            )
        ]


def searchable_document() -> ColumnElement[bool]:
    return Document.status.in_(SEARCHABLE)


@dataclass
class Hit:
    document_id: uuid.UUID
    page_no: int
    snippet: str
    score: float
    matched: tuple[str, ...]

    @property
    def key(self) -> tuple[uuid.UUID, int]:
        return self.document_id, self.page_no
