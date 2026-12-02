"""API request and response models."""

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Any

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field


def _strip_blank(value: object) -> object:
    if isinstance(value, str):
        value = value.strip()
        return value or None
    return value


Text = Annotated[Annotated[str, Field(max_length=500)] | None, BeforeValidator(_strip_blank)]
Money = Annotated[
    Annotated[Decimal, Field(max_digits=18, decimal_places=2)] | None,
    BeforeValidator(_strip_blank),
]
Rate = Annotated[
    Annotated[Decimal, Field(max_digits=18, decimal_places=4)] | None,
    BeforeValidator(_strip_blank),
]
CurrencyCode = Annotated[
    Annotated[str, Field(pattern=r"^[A-Z]{3}$")] | None, BeforeValidator(_strip_blank)
]
DateValue = Annotated[date | None, BeforeValidator(_strip_blank)]


class UploadedDocument(BaseModel):
    id: uuid.UUID
    filename: str
    status: str


class UploadResponse(BaseModel):
    batch_id: uuid.UUID
    documents: list[UploadedDocument]


class HealthResponse(BaseModel):
    status: str
    db: str
    redis: str


class InvoiceSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    invoice_index: int
    invoice_number: str | None
    invoice_date: date | None
    supplier_name: str | None
    total: Decimal | None
    currency: str | None


class DocumentSummary(BaseModel):
    id: uuid.UUID
    filename: str
    file_type: str
    status: str
    progress: int
    error_code: str | None
    error: str | None
    page_count: int | None
    batch_id: uuid.UUID | None
    uploaded_at: datetime
    updated_at: datetime
    invoice_count: int = 0
    error_count: int = 0
    warning_count: int = 0
    invoice: InvoiceSummary | None = None


class DocumentList(BaseModel):
    items: list[DocumentSummary]
    total: int
    page: int
    size: int


class HistoryEntry(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    stage: str
    status: str
    duration_ms: int | None
    detail: dict[str, Any] | None
    error: str | None
    created_at: datetime


class DocumentDetail(DocumentSummary):
    mime: str | None
    size_bytes: int | None
    sha256: str
    history: list[HistoryEntry]


class FieldOut(BaseModel):
    value: str | None
    confidence: float = 0.0
    evidence: str | None = None
    page: int | None = None
    note: str | None = None
    flags: list[str] = []
    rejected_value: str | None = None


class LineItemOut(BaseModel):
    line_no: int
    description: str | None
    quantity: Decimal | None
    unit_price: Decimal | None
    amount: Decimal | None
    confidence: float = 0.0
    evidence: str | None = None
    page: int | None = None
    flags: dict[str, list[str]] = {}


class IssueOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    rule: str
    severity: str
    field: str | None
    message: str


class CrossCheckOut(BaseModel):
    other_document_id: uuid.UUID | None
    other_filename: str | None
    result: str
    differences: list[dict[str, Any]]


class InvoiceOut(BaseModel):
    extraction_id: int
    invoice_index: int
    version: int
    page_start: int | None
    page_end: int | None
    model: str | None
    needs_review: bool
    is_invoice: bool
    fields: dict[str, FieldOut]
    line_items: list[LineItemOut]
    validation_errors: list[IssueOut]
    cross_checks: list[CrossCheckOut]


class ResultResponse(BaseModel):
    document_id: uuid.UUID
    status: str
    invoice_count: int
    review_count: int
    total: int  # invoices matching the request, before paging
    page: int
    size: int
    invoices: list[InvoiceOut]


class PageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    page_no: int
    sheet_name: str | None
    method: str
    ocr_confidence: float | None
    text: str


class TextResponse(BaseModel):
    document_id: uuid.UUID
    pages: list[PageOut]
    total: int
    page: int
    size: int


class LineItemIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    description: Text = None
    quantity: Rate = None
    unit_price: Rate = None
    amount: Money = None


class CorrectionRequest(BaseModel):
    """Only the fields that are present are changed. A null clears a value."""

    model_config = ConfigDict(extra="forbid")

    invoice_number: Text = None
    invoice_date: DateValue = None
    supplier_name: Text = None
    customer_name: Text = None
    subtotal: Money = None
    tax: Money = None
    total: Money = None
    currency: CurrencyCode = None
    line_items: Annotated[list[LineItemIn], Field(max_length=5000)] | None = None


class CorrectionResponse(BaseModel):
    document_id: uuid.UUID
    status: str
    invoice: InvoiceOut


class ReprocessResponse(BaseModel):
    id: uuid.UUID
    status: str


class ReprocessFailedResponse(BaseModel):
    count: int
    ids: list[uuid.UUID]


class BatchDocument(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    filename: str
    status: str
    progress: int
    error_code: str | None
    error: str | None


class BatchResponse(BaseModel):
    batch_id: uuid.UUID
    total: int
    finished: int
    progress: int
    done: bool
    counts: dict[str, int]
    documents: list[BatchDocument]


class SearchResult(BaseModel):
    document_id: uuid.UUID
    filename: str
    status: str
    page_no: int
    snippet: str
    score: float
    matched: list[str]
    invoices: list[InvoiceSummary]


class SearchResponse(BaseModel):
    query: str
    mode: str
    results: list[SearchResult]
