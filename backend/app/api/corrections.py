"""Manual correction of extracted values."""

import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.api import queries
from app.api.schemas import CorrectionRequest, CorrectionResponse
from app.core.config import Settings, get_settings
from app.core.errors import ApiError
from app.core.security import require_api_key
from app.db.models import DocumentStatus, Extraction
from app.db.session import get_db
from app.validation.corrections import apply_correction
from app.validation.service import revalidate_and_refresh

router = APIRouter(
    prefix="/api/documents", tags=["corrections"], dependencies=[Depends(require_api_key)]
)

CORRECTABLE = (DocumentStatus.DONE, DocumentStatus.NEEDS_REVIEW)
CORRECTED_BY = "api-key"  # there are no user accounts


@router.patch("/{document_id}/result", response_model=CorrectionResponse)
def correct_result(
    document_id: uuid.UUID,
    body: CorrectionRequest,
    invoice_index: int | None = Query(None, ge=1),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> CorrectionResponse:
    changes = body.model_dump(exclude_unset=True)
    line_items = changes.pop("line_items", None)
    if not changes and line_items is None:
        raise ApiError(422, "NO_CHANGES", "Send at least one field to correct.")
    document = queries.get_document(db, document_id)
    if document.status not in CORRECTABLE:
        raise ApiError(409, "DOCUMENT_BUSY", "Only processed documents can be corrected.")
    current = select(Extraction).where(Extraction.document_id == document_id, Extraction.is_current)
    if invoice_index is not None:
        current = current.where(Extraction.invoice_index == invoice_index)
    matches = db.scalars(current.limit(2).with_for_update()).all()
    if not matches:
        raise ApiError(404, "NOT_FOUND", "There is no extracted invoice to correct.")
    if len(matches) > 1:
        raise ApiError(
            422,
            "INVOICE_INDEX_REQUIRED",
            "This document holds several invoices; pass invoice_index.",
        )
    new, related = apply_correction(
        db, document, matches[0], changes, line_items, CORRECTED_BY, settings
    )
    db.commit()
    revalidate_and_refresh(sessionmaker(db.get_bind(), expire_on_commit=False), related, settings)
    db.refresh(document)
    db.refresh(new)
    (invoice,) = queries.invoices_out(db, [new])
    return CorrectionResponse(document_id=document.id, status=document.status, invoice=invoice)
