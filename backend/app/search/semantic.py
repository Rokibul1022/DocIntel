"""Nearest-neighbour search over chunk embeddings (cosine distance)."""

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.db.models import Document, Embedding
from app.search.embeddings import Embedder
from app.search.types import Hit, SearchFilters, searchable_document

SNIPPET_CHARS = 240
CHUNKS_PER_HIT = 4  # several chunks can come from one page
WIDEN_CANDIDATES = text("SET LOCAL hnsw.ef_search = 200")


def semantic_search(
    session: Session, query: str, filters: SearchFilters, limit: int, embedder: Embedder
) -> list[Hit]:
    (vector,) = embedder.encode([query])
    # Widen the HNSW candidate list so filtered searches still return enough rows.
    session.execute(WIDEN_CANDIDATES)
    distance = Embedding.embedding.cosine_distance(vector)
    rows = session.execute(
        select(Embedding.document_id, Embedding.page_no, Embedding.chunk_text, distance)
        .join(Document, Document.id == Embedding.document_id)
        .where(searchable_document(), *filters.on_page(Embedding.document_id, Embedding.page_no))
        .order_by(distance)
        .limit(limit * CHUNKS_PER_HIT)
    ).all()
    hits: dict[tuple, Hit] = {}
    for document_id, page_no, chunk, dist in rows:
        hit = Hit(document_id, page_no, chunk[:SNIPPET_CHARS], 1.0 - float(dist), ("semantic",))
        hits.setdefault(hit.key, hit)
    return list(hits.values())[:limit]
