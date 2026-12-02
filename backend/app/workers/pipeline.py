"""The document pipeline: stage runner, status changes and resumption."""

import logging
import time
import traceback
import uuid
from collections.abc import Callable, Generator
from contextlib import contextmanager
from enum import Enum
from typing import Any

from celery.exceptions import SoftTimeLimitExceeded
from sqlalchemy import func, select
from sqlalchemy.exc import OperationalError

from app.core.config import Settings
from app.core.errors import ProcessingError, ReasonCode, TransientError
from app.db.models import FINAL_STATUSES, Document, DocumentStatus
from app.validation.service import computed_status, lock_document
from app.workers import history, stages
from app.workers.history import add_history
from app.workers.stages import Context, Services, SessionFactory

logger = logging.getLogger(__name__)

STAGES: tuple[tuple[str, DocumentStatus, Callable[[Context], dict[str, Any]]], ...] = (
    ("ingest", DocumentStatus.INGESTING, stages.ingest_stage),
    ("extract", DocumentStatus.EXTRACTING, stages.extract_stage),
    ("validate", DocumentStatus.VALIDATING, stages.validate_stage),
    ("index", DocumentStatus.INDEXING, stages.index_stage),
)


class Outcome(Enum):
    COMPLETED = "completed"
    CONTINUE = "continue"  # progress was saved; run the stage again in a new task
    FAILED = "failed"


def mark_failed(
    sessions: SessionFactory,
    document_id: uuid.UUID,
    stage: str,
    code: ReasonCode,
    message: str,
    duration_ms: int | None = None,
) -> None:
    """Put the document in `failed` with its reason and record it in the history."""
    with sessions.begin() as session:
        document = session.get(Document, document_id)
        if document is None:
            return
        document.status = DocumentStatus.FAILED
        document.error_code = code
        document.error = message
        add_history(
            session,
            document_id,
            stage,
            history.FAILED,
            duration_ms=duration_ms,
            detail={"code": code},
            error=message,
        )
    logger.warning(
        "document failed",
        extra={"document_id": document_id, "stage": stage, "error_code": code},
    )


def _database_unavailable() -> TransientError:
    return TransientError(ReasonCode.DATABASE_UNAVAILABLE, "The database was unavailable.")


def run_stage(
    sessions: SessionFactory,
    document_id: uuid.UUID,
    stage: str,
    status: DocumentStatus,
    work: Callable[[], dict[str, Any]],
) -> Outcome:
    """Run one stage and record what happened.

    Permanent failures are recorded here. Transient errors are recorded and re-raised so
    the task is retried.
    """
    with sessions.begin() as session:
        document = session.get_one(Document, document_id)
        document.status = status
        document.error = None
        document.error_code = None
        add_history(session, document_id, stage, history.STARTED)
    context = {"document_id": document_id, "stage": stage}
    logger.info("stage started", extra=context)
    started = time.perf_counter()

    def elapsed() -> int:
        return int((time.perf_counter() - started) * 1000)

    def fail(code: ReasonCode, message: str) -> Outcome:
        mark_failed(sessions, document_id, stage, code, message, elapsed())
        return Outcome.FAILED

    try:
        detail = work()
    except ProcessingError as exc:
        return fail(exc.code, exc.message)
    except SoftTimeLimitExceeded:
        return fail(ReasonCode.TIME_LIMIT_EXCEEDED, "Processing exceeded the time limit.")
    except TransientError as exc:
        with sessions.begin() as session:
            add_history(
                session,
                document_id,
                stage,
                history.RETRYING,
                duration_ms=elapsed(),
                detail={"code": exc.code},
                error=exc.message,
            )
        raise
    except OperationalError as exc:
        raise _database_unavailable() from exc
    except Exception as exc:
        # Messages may contain document content: log only the type and where it was raised.
        frames = [
            f"{frame.filename}:{frame.lineno} in {frame.name}"
            for frame in traceback.extract_tb(exc.__traceback__)
        ]
        logger.error(
            "unexpected error at %s",
            " <- ".join(reversed(frames)),
            extra={**context, "error_type": type(exc).__name__},
        )
        return fail(ReasonCode.INTERNAL_ERROR, f"Unexpected error ({type(exc).__name__}).")

    duration = elapsed()
    outcome = Outcome.CONTINUE if detail.get("remaining") else Outcome.COMPLETED
    recorded = history.PARTIAL if outcome is Outcome.CONTINUE else history.COMPLETED
    with sessions.begin() as session:
        add_history(session, document_id, stage, recorded, duration_ms=duration, detail=detail)
    logger.info("stage %s", recorded, extra={**context, "duration_ms": duration})
    return outcome


@contextmanager
def document_lock(sessions: SessionFactory, document_id: uuid.UUID) -> Generator[bool]:
    """Allow one worker per document, even if a task is delivered twice."""
    key = document_id.int % (2**63)
    engine = sessions.kw["bind"]
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
        acquired = connection.scalar(select(func.pg_try_advisory_lock(key)))
        try:
            yield acquired
        finally:
            if acquired:
                connection.scalar(select(func.pg_advisory_unlock(key)))


def _finalize(sessions: SessionFactory, document_id: uuid.UUID) -> None:
    with sessions.begin() as session:
        lock_document(session, document_id)
        document = session.get_one(Document, document_id)
        document.status = computed_status(session, document_id)
        document.progress = 100


def _run_stages(context: Context) -> bool:
    sessions, document_id = context.sessions, context.document_id
    with sessions() as session:
        document = session.get(Document, document_id)
        if document is None or document.status in FINAL_STATUSES:
            logger.info("nothing to process", extra={"document_id": document_id})
            return False
        completed = history.completed_stages(session, document_id)

    for name, status, work in STAGES:
        if name in completed:
            continue
        with sessions() as session:
            attempts = history.unfinished_attempts(session, document_id, name)
        # A file that keeps killing the worker would otherwise be redelivered forever.
        if attempts > context.settings.task_max_retries:
            mark_failed(
                sessions,
                document_id,
                name,
                ReasonCode.WORKER_CRASHED,
                "Processing was interrupted too many times.",
            )
            return False
        outcome = run_stage(sessions, document_id, name, status, lambda work=work: work(context))
        if outcome is Outcome.CONTINUE:
            return True
        if outcome is Outcome.FAILED:
            return False

    _finalize(sessions, document_id)
    return False


def run_pipeline(
    document_id: uuid.UUID, sessions: SessionFactory, settings: Settings, services: Services
) -> bool:
    """Process a document from where it left off. True means: run again to continue."""
    try:
        with document_lock(sessions, document_id) as acquired:
            if not acquired:
                logger.info("already being processed", extra={"document_id": document_id})
                return False
            return _run_stages(Context(sessions, document_id, settings, services))
    except OperationalError as exc:
        raise _database_unavailable() from exc
