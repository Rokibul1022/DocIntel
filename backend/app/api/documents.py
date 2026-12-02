"""Document routes: upload, list, status, results, text and the original file."""

import uuid
from datetime import date
from pathlib import Path

from fastapi import APIRouter, Depends, File, Query, Request, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api import queries
from app.api.schemas import (
    DocumentDetail,
    DocumentList,
    HistoryEntry,
    PageOut,
    ReprocessResponse,
    ResultResponse,
    TextResponse,
    UploadedDocument,
    UploadResponse,
)
from app.core.config import Settings, get_settings
from app.core.errors import ApiError, ProcessingError, ReasonCode
from app.core.ratelimit import limiter, upload_limit
from app.core.security import require_api_key
from app.core.storage import FileTooLargeError, StoredFile, delete_stored, save_stream
from app.db.models import Document, DocumentPage, DocumentStatus, ProcessingHistory
from app.db.session import get_db
from app.ingestion.filetype import HEAD_BYTES, MIME_TYPES, FileKind, detect_kind, extension_of
from app.workers.history import add_history
from app.workers.queue import Enqueue, can_reprocess, enqueue_all, get_enqueuer, requeue

router = APIRouter(
    prefix="/api/documents", tags=["documents"], dependencies=[Depends(require_api_key)]
)

MAX_FILENAME_LENGTH = 255
MAX_PAGE_SIZE = 100
HISTORY_LIMIT = 200
INLINE_TYPES = frozenset({FileKind.PDF, FileKind.JPG, FileKind.PNG})


def clean_filename(name: str | None) -> str:
    """The original name is only ever displayed; strip paths and control characters."""
    base = (name or "").replace("\\", "/").rsplit("/", 1)[-1]
    base = "".join(ch for ch in base if ch.isprintable()).strip()
    if len(base) > MAX_FILENAME_LENGTH:
        extension = extension_of(base)[:16]
        base = base[: MAX_FILENAME_LENGTH - len(extension)] + extension
    return base or "unnamed"


def _check_type(upload: UploadFile, filename: str) -> FileKind:
    head = upload.file.read(HEAD_BYTES)
    upload.file.seek(0)
    try:
        return detect_kind(filename, head)
    except ProcessingError as exc:
        raise ApiError(415, exc.code, exc.message, {"filename": filename}) from exc


def _store(upload: UploadFile, batch_id: uuid.UUID, settings: Settings) -> Document:
    filename = clean_filename(upload.filename)
    kind = _check_type(upload, filename)
    try:
        stored: StoredFile = save_stream(
            upload.file, settings.upload_dir, extension_of(filename), settings.max_upload_bytes
        )
    except FileTooLargeError as exc:
        raise ApiError(
            413,
            ReasonCode.FILE_TOO_LARGE,
            f"File is larger than {settings.max_upload_mb} MB.",
            {"filename": filename},
        ) from exc
    return Document(
        id=uuid.uuid4(),
        filename=filename,
        stored_path=stored.stored_name,
        file_type=kind,
        mime=MIME_TYPES[kind],
        size_bytes=stored.size_bytes,
        sha256=stored.sha256,
        status=DocumentStatus.QUEUED,
        batch_id=batch_id,
    )


@router.post("", status_code=202, response_model=UploadResponse)
@limiter.limit(upload_limit)
def upload_documents(
    request: Request,
    files: list[UploadFile] = File(...),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    enqueue: Enqueue = Depends(get_enqueuer),
) -> UploadResponse:
    """Validate and store every file, then queue it. One bad file rejects the whole request."""
    if len(files) > settings.max_files_per_request:
        raise ApiError(
            422,
            "TOO_MANY_FILES",
            f"At most {settings.max_files_per_request} files are allowed per request.",
        )
    batch_id = uuid.uuid4()
    documents: list[Document] = []
    try:
        for upload in files:
            documents.append(_store(upload, batch_id, settings))
        db.add_all(documents)
        db.flush()
        for document in documents:
            add_history(db, document.id, "intake", "completed")
            add_history(db, document.id, "queue", "queued")
        db.commit()
    except Exception:
        for document in documents:
            delete_stored(settings.upload_dir, document.stored_path)
        raise

    enqueue_all(db, documents, enqueue)
    return UploadResponse(
        batch_id=batch_id,
        documents=[
            UploadedDocument(id=d.id, filename=d.filename, status=d.status) for d in documents
        ],
    )


@router.get("", response_model=DocumentList)
def list_documents(
    status: DocumentStatus | None = None,
    supplier: str | None = Query(None, max_length=200),
    invoice_number: str | None = Query(None, max_length=200),
    date_from: date | None = Query(None, alias="from"),
    date_to: date | None = Query(None, alias="to"),
    needs_review: bool | None = None,
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=MAX_PAGE_SIZE),
    db: Session = Depends(get_db),
) -> DocumentList:
    filters = queries.DocumentFilters(
        status, supplier, invoice_number, date_from, date_to, needs_review
    )
    return queries.list_documents(db, filters, page, size)


@router.get("/{document_id}", response_model=DocumentDetail)
def get_document(document_id: uuid.UUID, db: Session = Depends(get_db)) -> DocumentDetail:
    document = queries.get_document(db, document_id)
    latest = db.scalars(
        select(ProcessingHistory)
        .where(ProcessingHistory.document_id == document_id)
        .order_by(ProcessingHistory.id.desc())
        .limit(HISTORY_LIMIT)
    ).all()
    (summary,) = queries.summaries(db, [document])
    return DocumentDetail(
        **summary.model_dump(),
        mime=document.mime,
        size_bytes=document.size_bytes,
        sha256=document.sha256,
        history=[HistoryEntry.model_validate(entry) for entry in reversed(latest)],
    )


@router.get("/{document_id}/result", response_model=ResultResponse)
def get_result(
    document_id: uuid.UUID,
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=MAX_PAGE_SIZE),
    invoice_index: int | None = Query(None, ge=1),
    review_only: bool = False,
    db: Session = Depends(get_db),
) -> ResultResponse:
    document = queries.get_document(db, document_id)
    return queries.get_result(db, document, page, size, invoice_index, review_only)


@router.get("/{document_id}/text", response_model=TextResponse)
def get_text(
    document_id: uuid.UUID,
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=MAX_PAGE_SIZE),
    start_page: int = Query(1, ge=1),
    db: Session = Depends(get_db),
) -> TextResponse:
    queries.get_document(db, document_id)
    where = (DocumentPage.document_id == document_id, DocumentPage.page_no >= start_page)
    total = db.scalar(select(func.count()).select_from(DocumentPage).where(*where))
    pages = db.scalars(
        select(DocumentPage)
        .where(*where)
        .order_by(DocumentPage.page_no)
        .offset((page - 1) * size)
        .limit(size)
    ).all()
    return TextResponse(
        document_id=document_id,
        pages=[PageOut.model_validate(row) for row in pages],
        total=total,
        page=page,
        size=size,
    )


@router.get("/{document_id}/file", response_class=FileResponse)
def get_file(
    document_id: uuid.UUID,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> FileResponse:
    """The original upload. The path comes only from the database."""
    document = queries.get_document(db, document_id)
    root = Path(settings.upload_dir).resolve()
    path = (root / document.stored_path).resolve()
    if not path.is_relative_to(root) or not path.is_file():
        raise ApiError(404, ReasonCode.FILE_MISSING, "The stored file could not be found.")
    return FileResponse(
        path,
        media_type=document.mime or "application/octet-stream",
        filename=document.filename,
        content_disposition_type="inline" if document.file_type in INLINE_TYPES else "attachment",
    )


@router.post("/{document_id}/reprocess", status_code=202, response_model=ReprocessResponse)
def reprocess(
    document_id: uuid.UUID,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    enqueue: Enqueue = Depends(get_enqueuer),
) -> ReprocessResponse:
    document = queries.get_document(db, document_id)
    if not can_reprocess(document, settings):
        raise ApiError(409, "DOCUMENT_BUSY", "The document is still being processed.")
    requeue(db, [document], enqueue)
    return ReprocessResponse(id=document.id, status=document.status)
