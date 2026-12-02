"""Processing history: every stage change, failure and retry is recorded here."""

import uuid
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import ProcessingHistory

STARTED = "started"
COMPLETED = "completed"
PARTIAL = "partial"
FAILED = "failed"
RETRYING = "retrying"
QUEUED = "queued"


def add_history(
    session: Session,
    document_id: uuid.UUID,
    stage: str,
    status: str,
    *,
    duration_ms: int | None = None,
    detail: dict[str, Any] | None = None,
    error: str | None = None,
) -> None:
    session.add(
        ProcessingHistory(
            document_id=document_id,
            stage=stage,
            status=status,
            duration_ms=duration_ms,
            detail=detail,
            error=error,
        )
    )


def _entries(session: Session, document_id: uuid.UUID) -> list[ProcessingHistory]:
    return list(
        session.scalars(
            select(ProcessingHistory)
            .where(ProcessingHistory.document_id == document_id)
            .order_by(ProcessingHistory.id)
        )
    )


def completed_stages(session: Session, document_id: uuid.UUID) -> set[str]:
    """Stages finished since the document was last queued from the beginning."""
    done: set[str] = set()
    for entry in _entries(session, document_id):
        if entry.status == QUEUED and not (entry.detail or {}).get("resume"):
            done.clear()
        elif entry.status == COMPLETED:
            done.add(entry.stage)
    return done


def unfinished_attempts(session: Session, document_id: uuid.UUID, stage: str) -> int:
    """Starts of a stage since it was last queued or made progress."""
    history = ProcessingHistory
    last_progress = (
        select(func.coalesce(func.max(history.id), 0))
        .where(
            history.document_id == document_id,
            (history.status == QUEUED)
            | ((history.stage == stage) & history.status.in_([COMPLETED, PARTIAL])),
        )
        .scalar_subquery()
    )
    return session.scalar(
        select(func.count())
        .select_from(history)
        .where(
            history.document_id == document_id,
            history.stage == stage,
            history.status == STARTED,
            history.id > last_progress,
        )
    )
