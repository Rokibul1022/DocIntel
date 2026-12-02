"""Many invoices per document, page references for embeddings and cross-checks.

Revision ID: 0002
Revises: 0001
"""

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

UPGRADE = (
    "ALTER TABLE extractions ADD COLUMN invoice_index INT NOT NULL DEFAULT 1",
    "ALTER TABLE extractions ADD COLUMN page_start INT",
    "ALTER TABLE extractions ADD COLUMN page_end INT",
    # At most one current extraction for each invoice of a document.
    "CREATE UNIQUE INDEX ux_extractions_current ON extractions (document_id, invoice_index) "
    "WHERE is_current",
    # Duplicate and cross-verification lookups compare normalized invoice numbers.
    "CREATE INDEX ix_extractions_number_key ON extractions "
    "((lower(regexp_replace(invoice_number, '[^[:alnum:]]', '', 'g')))) WHERE is_current",
    "ALTER TABLE embeddings ADD COLUMN page_no INT NOT NULL DEFAULT 1",
    "ALTER TABLE cross_checks ADD COLUMN extraction_a BIGINT "
    "REFERENCES extractions ON DELETE CASCADE",
    "ALTER TABLE cross_checks ADD COLUMN extraction_b BIGINT "
    "REFERENCES extractions ON DELETE CASCADE",
    "CREATE INDEX ix_cross_checks_extraction_a ON cross_checks (extraction_a)",
    "CREATE INDEX ix_cross_checks_extraction_b ON cross_checks (extraction_b)",
)

DOWNGRADE = (
    "DROP INDEX ix_cross_checks_extraction_b",
    "DROP INDEX ix_cross_checks_extraction_a",
    "ALTER TABLE cross_checks DROP COLUMN extraction_b",
    "ALTER TABLE cross_checks DROP COLUMN extraction_a",
    "ALTER TABLE embeddings DROP COLUMN page_no",
    "DROP INDEX ix_extractions_number_key",
    "DROP INDEX ux_extractions_current",
    "ALTER TABLE extractions DROP COLUMN page_end",
    "ALTER TABLE extractions DROP COLUMN page_start",
    "ALTER TABLE extractions DROP COLUMN invoice_index",
)


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
