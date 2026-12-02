"""Initial schema (docs/PLAN.md section 6).

Revision ID: 0001
Revises:
"""

from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

STATEMENTS = (
    "CREATE EXTENSION IF NOT EXISTS vector",
    """
    CREATE TABLE documents (
      id UUID PRIMARY KEY,
      filename TEXT NOT NULL,
      stored_path TEXT NOT NULL,
      file_type TEXT NOT NULL,
      mime TEXT,
      size_bytes BIGINT,
      sha256 CHAR(64) NOT NULL,
      page_count INT,
      status TEXT NOT NULL,
      progress INT NOT NULL DEFAULT 0,
      error TEXT,
      error_code TEXT,
      batch_id UUID,
      uploaded_at TIMESTAMPTZ NOT NULL DEFAULT now(),
      updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
      CONSTRAINT documents_status_check CHECK (status IN (
        'uploaded', 'queued', 'ingesting', 'extracting', 'validating', 'indexing',
        'done', 'needs_review', 'failed'
      ))
    )
    """,
    "CREATE INDEX ix_documents_status ON documents (status)",
    "CREATE INDEX ix_documents_sha256 ON documents (sha256)",
    "CREATE INDEX ix_documents_batch_id ON documents (batch_id)",
    """
    CREATE TABLE document_pages (
      id BIGSERIAL PRIMARY KEY,
      document_id UUID NOT NULL REFERENCES documents ON DELETE CASCADE,
      page_no INT NOT NULL,
      sheet_name TEXT,
      method TEXT NOT NULL,
      text TEXT NOT NULL,
      ocr_confidence REAL,
      tsv tsvector GENERATED ALWAYS AS (to_tsvector('simple', text)) STORED
    )
    """,
    "CREATE INDEX ix_document_pages_tsv ON document_pages USING GIN (tsv)",
    "CREATE INDEX ix_document_pages_document_id ON document_pages (document_id)",
    """
    CREATE TABLE extractions (
      id BIGSERIAL PRIMARY KEY,
      document_id UUID NOT NULL REFERENCES documents ON DELETE CASCADE,
      version INT NOT NULL DEFAULT 1,
      invoice_number TEXT,
      invoice_date DATE,
      supplier_name TEXT,
      customer_name TEXT,
      subtotal NUMERIC(18,2),
      tax NUMERIC(18,2),
      total NUMERIC(18,2),
      currency CHAR(3),
      field_meta JSONB,
      raw_llm_json JSONB,
      model TEXT,
      is_current BOOLEAN NOT NULL DEFAULT true,
      created_at TIMESTAMPTZ NOT NULL DEFAULT now()
    )
    """,
    "CREATE INDEX ix_extractions_invoice_number ON extractions (invoice_number)",
    "CREATE INDEX ix_extractions_supplier_name ON extractions (supplier_name)",
    "CREATE INDEX ix_extractions_invoice_date ON extractions (invoice_date)",
    "CREATE INDEX ix_extractions_document_id ON extractions (document_id)",
    """
    CREATE TABLE line_items (
      id BIGSERIAL PRIMARY KEY,
      extraction_id BIGINT NOT NULL REFERENCES extractions ON DELETE CASCADE,
      line_no INT NOT NULL,
      description TEXT,
      quantity NUMERIC(18,4),
      unit_price NUMERIC(18,4),
      amount NUMERIC(18,2)
    )
    """,
    "CREATE INDEX ix_line_items_extraction_id ON line_items (extraction_id)",
    """
    CREATE TABLE validation_errors (
      id BIGSERIAL PRIMARY KEY,
      extraction_id BIGINT NOT NULL REFERENCES extractions ON DELETE CASCADE,
      rule TEXT NOT NULL,
      severity TEXT NOT NULL,
      field TEXT,
      message TEXT NOT NULL,
      resolved BOOLEAN NOT NULL DEFAULT false,
      created_at TIMESTAMPTZ NOT NULL DEFAULT now()
    )
    """,
    "CREATE INDEX ix_validation_errors_extraction_id ON validation_errors (extraction_id)",
    """
    CREATE TABLE corrections (
      id BIGSERIAL PRIMARY KEY,
      extraction_id BIGINT NOT NULL REFERENCES extractions,
      field TEXT NOT NULL,
      old_value TEXT,
      new_value TEXT,
      corrected_by TEXT,
      created_at TIMESTAMPTZ NOT NULL DEFAULT now()
    )
    """,
    """
    CREATE TABLE processing_history (
      id BIGSERIAL PRIMARY KEY,
      document_id UUID NOT NULL REFERENCES documents ON DELETE CASCADE,
      stage TEXT NOT NULL,
      status TEXT NOT NULL,
      duration_ms INT,
      detail JSONB,
      error TEXT,
      created_at TIMESTAMPTZ NOT NULL DEFAULT now()
    )
    """,
    "CREATE INDEX ix_processing_history_document_id ON processing_history (document_id)",
    """
    CREATE TABLE embeddings (
      id BIGSERIAL PRIMARY KEY,
      document_id UUID NOT NULL REFERENCES documents ON DELETE CASCADE,
      chunk_no INT NOT NULL,
      chunk_text TEXT NOT NULL,
      embedding vector(384) NOT NULL
    )
    """,
    "CREATE INDEX ix_embeddings_embedding ON embeddings USING hnsw (embedding vector_cosine_ops)",
    "CREATE INDEX ix_embeddings_document_id ON embeddings (document_id)",
    """
    CREATE TABLE cross_checks (
      id BIGSERIAL PRIMARY KEY,
      doc_a UUID NOT NULL REFERENCES documents,
      doc_b UUID REFERENCES documents,
      match_key TEXT NOT NULL,
      result TEXT NOT NULL,
      differences JSONB,
      created_at TIMESTAMPTZ NOT NULL DEFAULT now()
    )
    """,
)

# Children before parents.
TABLES = (
    "cross_checks",
    "embeddings",
    "processing_history",
    "corrections",
    "validation_errors",
    "line_items",
    "extractions",
    "document_pages",
    "documents",
)


def upgrade() -> None:
    for statement in STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    for table in TABLES:
        op.drop_table(table)
