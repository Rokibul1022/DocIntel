"""Write docs/database-schema.md from the migrated database.

    docker compose exec -T api python < scripts/schema_doc.py > docs/database-schema.md

Columns, types, keys and indexes are read from PostgreSQL. The meanings below are written by
hand; the script fails if a table or column has none.
"""

import sys

from sqlalchemy import create_engine, inspect, text

from app.core.config import get_settings

TABLES: dict[str, tuple[str, dict[str, str]]] = {
    "documents": (
        "One uploaded file and its processing state.",
        {
            "id": "Document identifier",
            "filename": "Original name, used for display only",
            "stored_path": "Random file name inside the upload folder",
            "file_type": "pdf, jpg, png, tiff, xlsx, xls or csv",
            "mime": "Content type sent when the file is downloaded",
            "size_bytes": "File size",
            "sha256": "Content hash, used to find identical files",
            "page_count": "Pages, image frames or spreadsheet blocks",
            "status": "State in the processing status machine",
            "progress": "0 to 100",
            "error": "Message shown to the user when processing failed",
            "error_code": "Machine-readable failure reason",
            "batch_id": "Files uploaded in the same request",
            "uploaded_at": "Upload time",
            "updated_at": "Last change",
        },
    ),
    "document_pages": (
        "Text of each page, image frame or spreadsheet block.",
        {
            "id": "Row identifier",
            "document_id": "Owning document",
            "page_no": "1-based page number",
            "sheet_name": "Worksheet name for spreadsheets",
            "method": "pdf_text, ocr or sheet",
            "text": "Extracted text",
            "ocr_confidence": "Mean word confidence, 0 to 100, for OCR pages",
            "tsv": "Full-text search vector, generated from the text",
        },
    ),
    "extractions": (
        "One invoice found in a document. Every change makes a new version.",
        {
            "id": "Row identifier",
            "document_id": "Owning document",
            "version": "1 for the first result; increases with corrections and reprocessing",
            "invoice_index": "Position of the invoice within the file",
            "page_start": "First page of the invoice",
            "page_end": "Last page of the invoice",
            "invoice_number": "Extracted value, or null",
            "invoice_date": "Extracted value, or null",
            "supplier_name": "Party issuing the invoice",
            "customer_name": "Party billed",
            "subtotal": "Amount before tax",
            "tax": "Tax amount",
            "total": "Amount due",
            "currency": "ISO 4217 code",
            "field_meta": "Per field: confidence, evidence, page, note, flags, rejected value",
            "raw_llm_json": "Validated model answer, before the evidence check",
            "model": "Model name, 'rules' for rule-based spreadsheet extraction",
            "is_current": "True for the version in use",
            "created_at": "Creation time",
        },
    ),
    "line_items": (
        "Rows of an invoice's item table.",
        {
            "id": "Row identifier",
            "extraction_id": "Owning invoice version",
            "line_no": "Order within the invoice",
            "description": "Item text",
            "quantity": "Quantity",
            "unit_price": "Price per unit",
            "amount": "Line total as written",
        },
    ),
    "validation_errors": (
        "Issues found by the validation rules.",
        {
            "id": "Row identifier",
            "extraction_id": "Invoice version checked",
            "rule": "Rule id (R01 to R14) or an extraction flag",
            "severity": "error or warning",
            "field": "Field concerned, if any",
            "message": "Explanation for the reviewer",
            "resolved": "Reserved; issues are recomputed instead",
            "created_at": "Creation time",
        },
    ),
    "corrections": (
        "Audit log of manual corrections.",
        {
            "id": "Row identifier",
            "extraction_id": "Version created by the correction",
            "field": "Corrected field, or line_items",
            "old_value": "Value before",
            "new_value": "Value after",
            "corrected_by": "Always 'api-key': there are no user accounts",
            "created_at": "Time of the correction",
        },
    ),
    "processing_history": (
        "Every stage start, completion, retry and failure.",
        {
            "id": "Row identifier",
            "document_id": "Document processed",
            "stage": "intake, queue, ingest, extract, validate, index, correction or task",
            "status": "started, completed, partial, retrying, queued or failed",
            "duration_ms": "Stage duration",
            "detail": "Counts, warnings or reason code",
            "error": "Failure message",
            "created_at": "Time of the entry",
        },
    ),
    "embeddings": (
        "Vectors of text chunks for semantic search.",
        {
            "id": "Row identifier",
            "document_id": "Owning document",
            "chunk_no": "Order within the document",
            "page_no": "Page the chunk comes from",
            "chunk_text": "Text that was embedded",
            "embedding": "384-dimension vector (all-MiniLM-L6-v2)",
        },
    ),
    "cross_checks": (
        "Comparison of an invoice with the same invoice in another document.",
        {
            "id": "Row identifier",
            "doc_a": "Document checked",
            "doc_b": "Other document, null when none was found",
            "extraction_a": "Invoice checked",
            "extraction_b": "Invoice compared with",
            "match_key": "Normalized invoice number",
            "result": "match, mismatch or no_counterpart",
            "differences": "Differing fields with both values",
            "created_at": "Time of the check",
        },
    ),
}

DIAGRAM = """```mermaid
%%{init: {'theme': 'neutral'}}%%
erDiagram
    documents ||--o{ document_pages : has
    documents ||--o{ extractions : "has invoices and versions"
    documents ||--o{ processing_history : logs
    documents ||--o{ embeddings : has
    documents ||--o{ cross_checks : "doc_a, doc_b"
    extractions ||--o{ line_items : contains
    extractions ||--o{ validation_errors : raises
    extractions ||--o{ corrections : "corrected by"
    extractions ||--o{ cross_checks : "extraction_a, extraction_b"
%s
```"""


def cell(value: object) -> str:
    return str(value).replace("|", "\\|")


def short_type(sql_type: str) -> str:
    return (
        sql_type.replace("timestamp with time zone", "timestamptz")
        .replace("double precision", "float8")
        .replace("character(", "char(")
    )


def main() -> None:
    engine = create_engine(get_settings().database_url)
    inspector = inspect(engine)
    actual = set(inspector.get_table_names()) - {"alembic_version"}
    if actual != set(TABLES):
        sys.exit(f"Tables differ from the descriptions: {sorted(actual ^ set(TABLES))}")
    sections, entities = [], []
    with engine.connect() as connection:
        revision = connection.scalar(text("SELECT version_num FROM alembic_version"))
        server = connection.scalar(text("SHOW server_version")).split()[0]
        for table, (purpose, meanings) in TABLES.items():
            columns = connection.execute(
                text(
                    "SELECT a.attname, format_type(a.atttypid, a.atttypmod), a.attnotnull, "
                    "pg_get_expr(d.adbin, d.adrelid), a.attgenerated "
                    "FROM pg_attribute a LEFT JOIN pg_attrdef d "
                    "ON d.adrelid = a.attrelid AND d.adnum = a.attnum "
                    "WHERE a.attrelid = to_regclass(:table) AND a.attnum > 0 "
                    "AND NOT a.attisdropped ORDER BY a.attnum"
                ),
                {"table": table},
            ).all()
            names = {column[0] for column in columns}
            if names != set(meanings):
                sys.exit(f"{table}: columns differ: {sorted(names ^ set(meanings))}")
            primary = set(inspector.get_pk_constraint(table)["constrained_columns"])
            references = {}
            for key in inspector.get_foreign_keys(table):
                target = f"{key['referred_table']}.{key['referred_columns'][0]}"
                cascade = " (cascade)" if key.get("options", {}).get("ondelete") else ""
                references[key["constrained_columns"][0]] = target + cascade
            lines = [
                f"### {table}",
                "",
                purpose,
                "",
                "| Column | Type | Null | Default | Key | Meaning |",
                "|---|---|---|---|---|---|",
            ]
            attributes = []
            for name, sql_type, required, default, generated in columns:
                key = []
                if name in primary:
                    key.append("PK")
                if name in references:
                    key.append(f"FK → {references[name]}")
                if generated:
                    default = "generated"
                elif default and default.startswith("nextval"):
                    default = "sequence"
                lines.append(
                    f"| `{name}` | {short_type(sql_type)} | {'no' if required else 'yes'} | "
                    f"{cell(default) if default else ''} | {', '.join(key)} | {meanings[name]} |"
                )
                kind = short_type(sql_type).split("(")[0].replace(" ", "_")
                marker = " PK" if name in primary else " FK" if name in references else ""
                attributes.append(f"        {kind} {name}{marker}")
            entities.append(f"    {table} {{\n" + "\n".join(attributes) + "\n    }")
            indexes = connection.execute(
                text(
                    "SELECT indexname, indexdef FROM pg_indexes WHERE schemaname = 'public' "
                    "AND tablename = :table ORDER BY indexname"
                ),
                {"table": table},
            ).all()
            lines += ["", "Indexes:", ""]
            for name, definition in indexes:
                unique = "unique, " if definition.startswith("CREATE UNIQUE") else ""
                lines.append(f"- `{name}`: {unique}{definition.split(' USING ', 1)[1]}")
            checks = inspector.get_check_constraints(table)
            if checks:
                lines += ["", "Constraints:", ""]
                lines += [f"- `{c['name']}`: {c['sqltext']}" for c in checks]
            sections.append("\n".join(lines))
    engine.dispose()
    header = f"""# Database schema

PostgreSQL {server} with the pgvector extension. Migration revision `{revision}`
(`backend/app/db/migrations/versions/`). This file is generated by `scripts/schema_doc.py`
from a migrated database; do not edit it by hand.

## Diagram

{DIAGRAM.replace("%s", chr(10).join(entities))}

## Tables
"""
    print(header)
    print("\n\n".join(sections))


main()
