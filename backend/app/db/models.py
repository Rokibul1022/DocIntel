"""ORM models mirroring the schema created by the Alembic migrations."""

import uuid
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    CHAR,
    REAL,
    BigInteger,
    Computed,
    Date,
    DateTime,
    ForeignKey,
    Numeric,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

EMBEDDING_DIMENSIONS = 384


class DocumentStatus(StrEnum):
    UPLOADED = "uploaded"
    QUEUED = "queued"
    INGESTING = "ingesting"
    EXTRACTING = "extracting"
    VALIDATING = "validating"
    INDEXING = "indexing"
    DONE = "done"
    NEEDS_REVIEW = "needs_review"
    FAILED = "failed"


FINAL_STATUSES = frozenset(
    {DocumentStatus.DONE, DocumentStatus.NEEDS_REVIEW, DocumentStatus.FAILED}
)


class Base(DeclarativeBase):
    type_annotation_map = {  # noqa: RUF012
        str: Text,
        datetime: DateTime(timezone=True),
        dict[str, Any]: JSONB,
        list[Any]: JSONB,
    }


def _pk() -> Mapped[int]:
    return mapped_column(BigInteger, primary_key=True, autoincrement=True)


def _created_at() -> Mapped[datetime]:
    return mapped_column(server_default=func.now())


def _document_fk() -> Mapped[uuid.UUID]:
    return mapped_column(ForeignKey("documents.id", ondelete="CASCADE"))


def _extraction_fk() -> Mapped[int]:
    return mapped_column(BigInteger, ForeignKey("extractions.id", ondelete="CASCADE"))


class Document(Base):
    __tablename__ = "documents"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    filename: Mapped[str]
    stored_path: Mapped[str]
    file_type: Mapped[str]
    mime: Mapped[str | None]
    size_bytes: Mapped[int | None] = mapped_column(BigInteger)
    sha256: Mapped[str] = mapped_column(CHAR(64))
    page_count: Mapped[int | None]
    status: Mapped[str]
    progress: Mapped[int] = mapped_column(server_default="0")
    error: Mapped[str | None]
    error_code: Mapped[str | None]
    batch_id: Mapped[uuid.UUID | None]
    uploaded_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())


class DocumentPage(Base):
    __tablename__ = "document_pages"

    id: Mapped[int] = _pk()
    document_id: Mapped[uuid.UUID] = _document_fk()
    page_no: Mapped[int]
    sheet_name: Mapped[str | None]
    method: Mapped[str]
    text: Mapped[str]
    ocr_confidence: Mapped[float | None] = mapped_column(REAL)
    tsv: Mapped[str | None] = mapped_column(
        TSVECTOR,
        Computed("to_tsvector('simple', text)", persisted=True),
        deferred=True,
    )


class Extraction(Base):
    __tablename__ = "extractions"

    id: Mapped[int] = _pk()
    document_id: Mapped[uuid.UUID] = _document_fk()
    version: Mapped[int] = mapped_column(server_default="1")
    invoice_index: Mapped[int] = mapped_column(server_default="1")
    page_start: Mapped[int | None]
    page_end: Mapped[int | None]
    invoice_number: Mapped[str | None]
    invoice_date: Mapped[date | None] = mapped_column(Date)
    supplier_name: Mapped[str | None]
    customer_name: Mapped[str | None]
    subtotal: Mapped[Decimal | None] = mapped_column(Numeric(18, 2))
    tax: Mapped[Decimal | None] = mapped_column(Numeric(18, 2))
    total: Mapped[Decimal | None] = mapped_column(Numeric(18, 2))
    currency: Mapped[str | None] = mapped_column(CHAR(3))
    field_meta: Mapped[dict[str, Any] | None]
    raw_llm_json: Mapped[dict[str, Any] | None]
    model: Mapped[str | None]
    is_current: Mapped[bool] = mapped_column(server_default="true")
    created_at: Mapped[datetime] = _created_at()


class LineItem(Base):
    __tablename__ = "line_items"

    id: Mapped[int] = _pk()
    extraction_id: Mapped[int] = _extraction_fk()
    line_no: Mapped[int]
    description: Mapped[str | None]
    quantity: Mapped[Decimal | None] = mapped_column(Numeric(18, 4))
    unit_price: Mapped[Decimal | None] = mapped_column(Numeric(18, 4))
    amount: Mapped[Decimal | None] = mapped_column(Numeric(18, 2))


class ValidationError(Base):
    __tablename__ = "validation_errors"

    id: Mapped[int] = _pk()
    extraction_id: Mapped[int] = _extraction_fk()
    rule: Mapped[str]
    severity: Mapped[str]
    field: Mapped[str | None]
    message: Mapped[str]
    resolved: Mapped[bool] = mapped_column(server_default="false")
    created_at: Mapped[datetime] = _created_at()


class Correction(Base):
    __tablename__ = "corrections"

    id: Mapped[int] = _pk()
    extraction_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("extractions.id"))
    field: Mapped[str]
    old_value: Mapped[str | None]
    new_value: Mapped[str | None]
    corrected_by: Mapped[str | None]
    created_at: Mapped[datetime] = _created_at()


class ProcessingHistory(Base):
    __tablename__ = "processing_history"

    id: Mapped[int] = _pk()
    document_id: Mapped[uuid.UUID] = _document_fk()
    stage: Mapped[str]
    status: Mapped[str]
    duration_ms: Mapped[int | None]
    detail: Mapped[dict[str, Any] | None]
    error: Mapped[str | None]
    created_at: Mapped[datetime] = _created_at()


class Embedding(Base):
    __tablename__ = "embeddings"

    id: Mapped[int] = _pk()
    document_id: Mapped[uuid.UUID] = _document_fk()
    chunk_no: Mapped[int]
    page_no: Mapped[int] = mapped_column(server_default="1")
    chunk_text: Mapped[str]
    embedding: Mapped[Any] = mapped_column(Vector(EMBEDDING_DIMENSIONS))


class CrossCheck(Base):
    __tablename__ = "cross_checks"

    id: Mapped[int] = _pk()
    doc_a: Mapped[uuid.UUID] = mapped_column(ForeignKey("documents.id"))
    doc_b: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("documents.id"))
    extraction_a: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("extractions.id", ondelete="CASCADE")
    )
    extraction_b: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("extractions.id", ondelete="CASCADE")
    )
    match_key: Mapped[str]
    result: Mapped[str]
    differences: Mapped[list[Any] | None]
    created_at: Mapped[datetime] = _created_at()
