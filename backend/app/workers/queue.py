"""Put documents on the queue, and reprocess them."""

import logging
import uuid
from collections.abc import Callable, Sequence
from datetime import UTC, datetime, timedelta

from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import ReasonCode
from app.db.models import FINAL_STATUSES, Document, DocumentStatus
from app.workers import history
from app.workers.history import add_history
from app.workers.tasks import process_document

logger = logging.getLogger(__name__)

Enqueue = Callable[[uuid.UUID], None]

# Failures of the language model keep the pages and finished invoices.
RESUMABLE = frozenset(
    {
        ReasonCode.LLM_RATE_LIMITED,
        ReasonCode.LLM_TIMEOUT,
        ReasonCode.LLM_UNAVAILABLE,
        ReasonCode.LLM_AUTH_FAILED,
    }
)


def get_enqueuer() -> Enqueue:
    return lambda document_id: process_document.delay(str(document_id))


def enqueue_all(db: Session, documents: Sequence[Document], enqueue: Enqueue) -> None:
    """Queue each document. If the queue is down, the failure is stored and reprocessable."""
    for document in documents:
        try:
            enqueue(document.id)
        except Exception as exc:  # broker client libraries raise many unrelated types
            logger.error(
                "enqueue failed",
                extra={"document_id": document.id, "error_type": type(exc).__name__},
            )
            message = "The processing queue was unavailable."
            document.status = DocumentStatus.FAILED
            document.error_code = ReasonCode.QUEUE_UNAVAILABLE
            document.error = message
            add_history(db, document.id, "queue", history.FAILED, error=message)
            db.commit()


def can_reprocess(document: Document, settings: Settings) -> bool:
    """Finished documents, and ones stuck for longer than any task may run."""
    if document.status in FINAL_STATUSES:
        return True
    stale_after = timedelta(seconds=settings.task_time_limit)
    return datetime.now(UTC) - document.updated_at > stale_after


def requeue(db: Session, documents: Sequence[Document], enqueue: Enqueue) -> None:
    for document in documents:
        resume = document.status == DocumentStatus.FAILED and document.error_code in RESUMABLE
        document.status = DocumentStatus.QUEUED
        document.error = None
        document.error_code = None
        if not resume:
            document.progress = 0
        add_history(db, document.id, "queue", history.QUEUED, detail={"resume": resume})
    db.commit()
    enqueue_all(db, documents, enqueue)
