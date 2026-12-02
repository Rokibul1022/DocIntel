"""The work done by each pipeline stage."""

import logging
import uuid
from collections import Counter
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from celery.exceptions import SoftTimeLimitExceeded
from sqlalchemy import delete, select, update
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings
from app.core.errors import ProcessingError, ReasonCode, TransientError
from app.db.models import (
    CrossCheck,
    Document,
    DocumentPage,
    Embedding,
    Extraction,
)
from app.extraction.extract import InvoiceExtractor
from app.extraction.persist import save_invoice
from app.extraction.segment import Segment, segment_pages
from app.extraction.spreadsheet_extractor import SpreadsheetExtractor
from app.extraction.types import InvoiceResult, SourcePage, empty_fields
from app.ingestion.filetype import FileKind
from app.ingestion.router import ingest
from app.ingestion.spreadsheet import read_workbook
from app.search.embeddings import Embedder
from app.search.index import index_document
from app.validation.duplicates import SPREADSHEET_TYPES
from app.validation.service import revalidate_and_refresh, validate_document

logger = logging.getLogger(__name__)

SessionFactory = sessionmaker[Session]
INGEST_SHARE = 40
EXTRACT_SHARE = 80
VALIDATE_SHARE = 90
INDEX_SHARE = 99
INDEX_ATTEMPTS = 2


@dataclass(frozen=True)
class Services:
    extractor: InvoiceExtractor
    embedder: Embedder


@dataclass(frozen=True)
class Context:
    sessions: SessionFactory
    document_id: uuid.UUID
    settings: Settings
    services: Services

    def set_progress(self, session: Session, percent: int) -> None:
        session.get_one(Document, self.document_id).progress = percent


def reset_results(context: Context) -> set[int]:
    """Clear earlier results before a fresh run. Old extractions are kept as history.

    Returns invoices elsewhere that were compared with them and need revalidating.
    """
    document_id = context.document_id
    with context.sessions.begin() as session:
        own = select(Extraction.id).where(Extraction.document_id == document_id)
        related = set(
            session.scalars(
                select(CrossCheck.extraction_a).where(
                    CrossCheck.doc_b == document_id, CrossCheck.doc_a != document_id
                )
            )
        )
        session.execute(delete(CrossCheck).where(CrossCheck.extraction_a.in_(own)))
        session.execute(
            update(Extraction).where(Extraction.document_id == document_id).values(is_current=False)
        )
        session.execute(delete(DocumentPage).where(DocumentPage.document_id == document_id))
        session.execute(delete(Embedding).where(Embedding.document_id == document_id))
        context.set_progress(session, 0)
    return related


def ingest_stage(context: Context) -> dict[str, Any]:
    """Extract page text and store it, committing in batches so large files stream."""
    sessions, document_id, settings = context.sessions, context.document_id, context.settings
    related = reset_results(context)
    revalidate_and_refresh(sessions, related, settings)
    with sessions() as session:
        document = session.get_one(Document, document_id)
        path = Path(settings.upload_dir) / document.stored_path
        filename = document.filename

    stream = ingest(path, filename, settings)
    methods: Counter[str] = Counter()
    low_quality: list[int] = []
    batch: list[DocumentPage] = []
    stored = 0
    characters = 0

    def flush() -> None:
        nonlocal stored
        with sessions.begin() as session:
            session.add_all(batch)
            document = session.get_one(Document, document_id)
            stored += len(batch)
            document.page_count = stream.total_pages
            document.progress = stored * INGEST_SHARE // max(stream.total_pages, 1)
        batch.clear()

    for page in stream.pages:
        text = page.text.replace("\x00", "")  # PostgreSQL text cannot hold NUL
        characters += len(text.strip())
        methods[page.method] += 1
        if page.ocr_confidence is not None and page.ocr_confidence < settings.ocr_min_confidence:
            low_quality.append(page.page_no)
        batch.append(
            DocumentPage(
                document_id=document_id,
                page_no=page.page_no,
                sheet_name=page.sheet_name,
                method=page.method,
                text=text,
                ocr_confidence=page.ocr_confidence,
            )
        )
        if len(batch) >= settings.page_commit_batch:
            flush()
    if batch:
        flush()

    if characters == 0:
        raise ProcessingError(ReasonCode.NO_CONTENT, "No text could be extracted from the file.")

    warnings = list(stream.warnings)
    if low_quality:
        warnings.append("low_quality_scan")
    return {
        "pages": stored,
        "methods": dict(methods),
        "low_quality_pages": low_quality,
        "warnings": warnings,
    }


def _load_pages(session: Session, document_id: uuid.UUID) -> list[SourcePage]:
    rows = session.scalars(
        select(DocumentPage)
        .where(DocumentPage.document_id == document_id)
        .order_by(DocumentPage.page_no)
    )
    return [
        SourcePage(row.page_no, row.text, row.ocr_confidence, row.sheet_name, row.method)
        for row in rows
    ]


def _failed_invoice(segment: Segment, code: ReasonCode) -> InvoiceResult:
    """A placeholder so a failed invoice in a large file stays visible for review."""
    return InvoiceResult(
        invoice_index=segment.index,
        page_start=segment.pages[0].page_no,
        page_end=segment.pages[-1].page_no,
        fields=empty_fields(),
        error=code,
    )


def _save(context: Context, results: list[InvoiceResult], progress: int) -> None:
    with context.sessions.begin() as session:
        for result in results:
            save_invoice(session, context.document_id, result)
        context.set_progress(session, progress)


def _extract_spreadsheet(
    context: Context, path: Path, kind: str, pages: list[SourcePage]
) -> dict[str, Any] | None:
    sheets = read_workbook(path, FileKind(kind), context.settings)
    extractor = SpreadsheetExtractor(context.services.extractor)
    results = extractor.extract(sheets, pages)
    if results is None:
        return None
    _save(context, results, EXTRACT_SHARE)
    return {
        "method": "spreadsheet",
        "invoices": len(results),
        "models": extractor.used_models,
        "warnings": extractor.warnings,
        "remaining": 0,
    }


def _extract_batch(
    context: Context, batch: list[Segment], filename: str, total: int, already: int
) -> tuple[set[str], list[int]]:
    """Extract several invoices at once, saving each as soon as it is ready.

    Requests run on threads; only this thread uses the database. A new request starts only
    when an earlier one has finished. After a failure that stops the stage, nothing new is
    sent, and the requests already under way are still saved.
    """
    models: set[str] = set()
    failed: list[int] = []
    problem: ProcessingError | TransientError | None = None
    finished = already
    workers = max(context.settings.llm_concurrency, 1)
    waiting = iter(batch)
    running: dict[Future[InvoiceResult], Segment] = {}
    pool = ThreadPoolExecutor(workers, thread_name_prefix="llm")

    def start_next() -> None:
        if (segment := next(waiting, None)) is not None:
            running[pool.submit(context.services.extractor.extract, segment, filename)] = segment

    try:
        for _ in range(workers):
            start_next()
        while running:
            ready, _ = wait(running, return_when=FIRST_COMPLETED)
            for future in sorted(ready, key=lambda item: running[item].index):
                segment = running.pop(future)
                try:
                    result = future.result()
                except (ProcessingError, TransientError) as exc:
                    # One unreadable answer must not discard the other invoices of a large file.
                    if exc.code != ReasonCode.LLM_INVALID_JSON or total == 1:
                        problem = problem or exc
                        continue
                    result = _failed_invoice(segment, exc.code)
                    failed.append(segment.index)
                models.update(filter(None, (result.model or "").split(",")))
                finished += 1
                share = INGEST_SHARE + (EXTRACT_SHARE - INGEST_SHARE) * finished // total
                _save(context, [result], share)
                if problem is None:
                    start_next()
    finally:
        pool.shutdown(wait=True, cancel_futures=True)
    if problem:
        raise problem
    return models, sorted(failed)


def extract_stage(context: Context) -> dict[str, Any]:
    """Extract the next batch of invoices. Finished ones are kept across retries."""
    sessions, document_id, settings = context.sessions, context.document_id, context.settings
    with sessions() as session:
        document = session.get_one(Document, document_id)
        path = Path(settings.upload_dir) / document.stored_path
        kind, filename = document.file_type, document.filename
        pages = _load_pages(session, document_id)
        done = set(
            session.scalars(
                select(Extraction.invoice_index).where(
                    Extraction.document_id == document_id, Extraction.is_current
                )
            )
        )
    if kind in SPREADSHEET_TYPES:
        detail = _extract_spreadsheet(context, path, kind, pages)
        if detail is not None:
            return detail  # otherwise the sheet is a free-form layout: read it as text

    segments = segment_pages([page for page in pages if page.text.strip()])
    pending = [segment for segment in segments if segment.index not in done]
    batch = pending[: settings.extraction_batch_size]
    models, failed = _extract_batch(context, batch, filename, len(segments), len(done))
    return {
        "method": "llm",
        "invoices": len(segments),
        "extracted": len(done) + len(batch),
        "failed_invoices": failed,
        "models": sorted(models),
        "remaining": len(pending) - len(batch),
    }


def validate_stage(context: Context) -> dict[str, Any]:
    detail = validate_document(context.sessions, context.document_id, context.settings)
    with context.sessions.begin() as session:
        context.set_progress(session, VALIDATE_SHARE)
    return detail


def index_stage(context: Context) -> dict[str, Any]:
    """Embed the pages. If it keeps failing, the document goes to review with a note."""
    for attempt in range(1, INDEX_ATTEMPTS + 1):
        try:
            chunks = index_document(
                context.sessions, context.document_id, context.services.embedder, context.settings
            )
            break
        except (OperationalError, SoftTimeLimitExceeded):
            raise
        except Exception as exc:  # model loading and inference raise many unrelated types
            logger.warning(
                "indexing attempt %s failed",
                attempt,
                extra={"document_id": context.document_id, "error_type": type(exc).__name__},
            )
    else:
        return {"chunks": 0, "warnings": ["index_failed: semantic search is unavailable"]}
    with context.sessions.begin() as session:
        context.set_progress(session, INDEX_SHARE)
    return {"chunks": chunks}
