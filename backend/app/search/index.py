"""Embed a document's pages into pgvector."""

import uuid

from sqlalchemy import delete, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings
from app.db.models import DocumentPage, Embedding
from app.search.embeddings import Embedder, chunk_text


def index_document(
    sessions: sessionmaker[Session],
    document_id: uuid.UUID,
    embedder: Embedder,
    settings: Settings,
) -> int:
    """Replace the document's embeddings. Returns the number of chunks stored."""
    with sessions() as session:
        pages = session.execute(
            select(DocumentPage.page_no, DocumentPage.text)
            .where(DocumentPage.document_id == document_id)
            .order_by(DocumentPage.page_no)
        ).all()
    chunks = [
        (page_no, chunk)
        for page_no, text in pages
        for chunk in chunk_text(text, settings.chunk_chars, settings.chunk_overlap)
    ]
    with sessions.begin() as session:
        session.execute(delete(Embedding).where(Embedding.document_id == document_id))
    size = settings.embedding_batch_size
    for start in range(0, len(chunks), size):
        batch = chunks[start : start + size]
        vectors = embedder.encode([text for _, text in batch])
        with sessions.begin() as session:
            session.add_all(
                Embedding(
                    document_id=document_id,
                    chunk_no=start + offset + 1,
                    page_no=page_no,
                    chunk_text=text,
                    embedding=vector,
                )
                for offset, ((page_no, text), vector) in enumerate(zip(batch, vectors, strict=True))
            )
    return len(chunks)
