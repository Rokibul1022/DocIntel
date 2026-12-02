"""Job control and batch progress."""

import uuid
from collections import Counter

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.schemas import BatchDocument, BatchResponse, ReprocessFailedResponse
from app.core.errors import ApiError
from app.core.security import require_api_key
from app.db.models import FINAL_STATUSES, Document, DocumentStatus
from app.db.session import get_db
from app.workers.queue import Enqueue, get_enqueuer, requeue

router = APIRouter(prefix="/api", tags=["jobs"], dependencies=[Depends(require_api_key)])

REPROCESS_LIMIT = 1000


@router.post("/jobs/reprocess-failed", status_code=202, response_model=ReprocessFailedResponse)
def reprocess_failed(
    db: Session = Depends(get_db), enqueue: Enqueue = Depends(get_enqueuer)
) -> ReprocessFailedResponse:
    """Queue every failed document again (oldest first, up to 1000 per call)."""
    documents = db.scalars(
        select(Document)
        .where(Document.status == DocumentStatus.FAILED)
        .order_by(Document.uploaded_at)
        .limit(REPROCESS_LIMIT)
        .with_for_update(skip_locked=True)
    ).all()
    requeue(db, documents, enqueue)
    return ReprocessFailedResponse(count=len(documents), ids=[d.id for d in documents])


@router.get("/batches/{batch_id}", response_model=BatchResponse)
def get_batch(batch_id: uuid.UUID, db: Session = Depends(get_db)) -> BatchResponse:
    documents = db.scalars(
        select(Document)
        .where(Document.batch_id == batch_id)
        .order_by(Document.uploaded_at, Document.filename)
    ).all()
    if not documents:
        raise ApiError(404, "NOT_FOUND", "No batch with this id.")
    finished = [d for d in documents if d.status in FINAL_STATUSES]
    progress = sum(100 if d.status in FINAL_STATUSES else d.progress for d in documents)
    return BatchResponse(
        batch_id=batch_id,
        total=len(documents),
        finished=len(finished),
        progress=progress // len(documents),
        done=len(finished) == len(documents),
        counts=dict(Counter(d.status for d in documents)),
        documents=[BatchDocument.model_validate(d) for d in documents],
    )
