"""Keyword, semantic and hybrid search."""

import logging
from datetime import date
from enum import StrEnum

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.api.schemas import InvoiceSummary, SearchResponse, SearchResult
from app.core.config import Settings, get_settings
from app.core.errors import ApiError
from app.core.security import require_api_key
from app.db.models import Document, Extraction
from app.db.session import get_db
from app.search.embeddings import Embedder, get_embedder
from app.search.hybrid import fuse
from app.search.keyword import keyword_search
from app.search.semantic import semantic_search
from app.search.types import Hit, SearchFilters

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api", tags=["search"], dependencies=[Depends(require_api_key)])

MAX_INVOICES_PER_HIT = 5


class SearchMode(StrEnum):
    KEYWORD = "keyword"
    SEMANTIC = "semantic"
    HYBRID = "hybrid"


def _semantic(
    db: Session, query: str, filters: SearchFilters, limit: int, embedder: Embedder
) -> list[Hit]:
    try:
        return semantic_search(db, query, filters, limit, embedder)
    except SQLAlchemyError:
        raise
    except Exception as exc:  # model loading and inference raise many unrelated types
        logger.error("semantic search failed", extra={"error_type": type(exc).__name__})
        raise ApiError(
            503, "SEARCH_UNAVAILABLE", "Semantic search is unavailable. Try keyword search."
        ) from exc


def _results(db: Session, hits: list[Hit], filters: SearchFilters) -> list[SearchResult]:
    ids = {hit.document_id for hit in hits}
    documents = {d.id: d for d in db.scalars(select(Document).where(Document.id.in_(ids)))}
    invoices = db.scalars(
        select(Extraction)
        .where(Extraction.document_id.in_(ids), Extraction.is_current, *filters.conditions())
        .order_by(Extraction.invoice_index)
    ).all()
    results = []
    for hit in hits:
        document = documents[hit.document_id]
        on_page = [
            InvoiceSummary.model_validate(invoice)
            for invoice in invoices
            if invoice.document_id == hit.document_id
            and (invoice.page_start or 1) <= hit.page_no <= (invoice.page_end or hit.page_no)
        ]
        results.append(
            SearchResult(
                document_id=hit.document_id,
                filename=document.filename,
                status=document.status,
                page_no=hit.page_no,
                snippet=hit.snippet,
                score=round(hit.score, 6),
                matched=list(hit.matched),
                invoices=on_page[:MAX_INVOICES_PER_HIT],
            )
        )
    return results


@router.get("/search", response_model=SearchResponse)
def search(
    q: str = Query(..., min_length=1, max_length=500),
    mode: SearchMode = SearchMode.HYBRID,
    supplier: str | None = Query(None, max_length=200),
    date_from: date | None = Query(None, alias="from"),
    date_to: date | None = Query(None, alias="to"),
    limit: int = Query(20, ge=1, le=50),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    embedder: Embedder = Depends(get_embedder),
) -> SearchResponse:
    query = q.strip()
    if not query:
        raise ApiError(422, "VALIDATION_ERROR", "The search text is empty.")
    filters = SearchFilters(supplier, date_from, date_to)
    candidates = max(limit, settings.search_candidates)
    if mode is SearchMode.KEYWORD:
        hits = keyword_search(db, query, filters, limit)
    elif mode is SearchMode.SEMANTIC:
        hits = _semantic(db, query, filters, limit, embedder)
    else:
        hits = fuse(
            [
                keyword_search(db, query, filters, candidates),
                _semantic(db, query, filters, candidates, embedder),
            ],
            limit,
        )
    return SearchResponse(query=query, mode=mode, results=_results(db, hits, filters))
