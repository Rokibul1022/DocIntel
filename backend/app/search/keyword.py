"""PostgreSQL full-text search over page text, plus invoice number and supplier matches."""

from sqlalchemy import func, literal_column, or_, select
from sqlalchemy.orm import Session

from app.db.models import Document, DocumentPage, Extraction
from app.search.types import Hit, SearchFilters, searchable_document

CONFIG = literal_column("'simple'")
HEADLINE = "StartSel=«, StopSel=», MaxWords=30, MinWords=10, MaxFragments=1"
SNIPPET_CHARS = 200
FIELD_MATCH_SCORE = 1.0


def _text_hits(session: Session, query: str, filters: SearchFilters, limit: int) -> list[Hit]:
    ts_query = func.websearch_to_tsquery(CONFIG, query)
    rank = func.ts_rank_cd(DocumentPage.tsv, ts_query)
    ranked = (
        select(DocumentPage.id, rank.label("rank"))
        .join(Document, Document.id == DocumentPage.document_id)
        .where(
            DocumentPage.tsv.op("@@")(ts_query),
            searchable_document(),
            *filters.on_page(DocumentPage.document_id, DocumentPage.page_no),
        )
        .order_by(rank.desc(), DocumentPage.id)
        .limit(limit)
        .subquery()
    )
    # Headlines are costly, so they are built only for the rows that are returned.
    rows = session.execute(
        select(
            DocumentPage.document_id,
            DocumentPage.page_no,
            func.ts_headline(CONFIG, DocumentPage.text, ts_query, HEADLINE),
            ranked.c.rank,
        )
        .join(ranked, ranked.c.id == DocumentPage.id)
        .order_by(ranked.c.rank.desc(), DocumentPage.id)
    ).all()
    return [
        Hit(document_id, page_no, snippet, float(score), ("keyword",))
        for document_id, page_no, snippet, score in rows
    ]


def _field_hits(session: Session, query: str, filters: SearchFilters, limit: int) -> list[Hit]:
    """Partial invoice numbers and supplier names, which full-text search would miss."""
    rows = session.execute(
        select(
            Extraction.document_id,
            Extraction.page_start,
            Extraction.invoice_number,
            Extraction.supplier_name,
        )
        .join(Document, Document.id == Extraction.document_id)
        .where(
            Extraction.is_current,
            searchable_document(),
            or_(
                Extraction.invoice_number.icontains(query, autoescape=True),
                Extraction.supplier_name.icontains(query, autoescape=True),
            ),
            *filters.conditions(),
        )
        .order_by(Document.uploaded_at.desc(), Extraction.invoice_index)
        .limit(limit)
    ).all()
    return [
        Hit(
            document_id,
            page_start or 1,
            " · ".join(filter(None, (number, supplier)))[:SNIPPET_CHARS],
            FIELD_MATCH_SCORE,
            ("keyword",),
        )
        for document_id, page_start, number, supplier in rows
    ]


def keyword_search(session: Session, query: str, filters: SearchFilters, limit: int) -> list[Hit]:
    """Field matches first, then pages ranked by text relevance; one hit per page."""
    merged: dict[tuple, Hit] = {}
    text_hits = _text_hits(session, query, filters, limit)
    snippets = {hit.key: hit.snippet for hit in text_hits}
    for hit in _field_hits(session, query, filters, limit) + text_hits:
        if hit.key not in merged:
            hit.snippet = snippets.get(hit.key, hit.snippet)
            merged[hit.key] = hit
    return list(merged.values())[:limit]
