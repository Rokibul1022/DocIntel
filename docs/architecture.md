# DocIntel architecture

DocIntel takes business documents (PDF, JPG, PNG, TIFF, XLSX, XLS, CSV), extracts their text,
pulls out invoice fields, validates them, cross-checks documents against each other, and makes
everything searchable through a REST API and a web interface. One file may hold many invoices.

## 1. System overview

![DocIntel system architecture](diagrams/architecture.svg)

## 2. Components

| Component | Technology | Responsibility |
|---|---|---|
| `web` | Next.js (App Router), Tailwind | Upload, progress, review, correction, search. Adds the API key on the server, so the browser never holds it. |
| `api` | FastAPI, Pydantic v2 | Authentication, rate limits, upload checks, reads, corrections, search, job control. No OCR or LLM calls; it embeds search queries. |
| `redis` | Redis 7 | Task queue, rate-limit counters and the cache of validated LLM answers. |
| `worker` | Celery | Runs the pipeline: OCR, extraction, validation, cross-verification and embeddings. |
| `postgres` | PostgreSQL 16 + pgvector | Metadata, page text, results, validation errors, corrections, history and vectors. |
| uploads volume | Docker volume | Original files under random names, shared by `api` and `worker`. |
| Groq API | `openai/gpt-oss-120b`, falling back to `openai/gpt-oss-20b` | Field extraction from text. The only external service. |

## 3. Request and processing flow

```mermaid
%%{init: {'theme': 'neutral'}}%%
sequenceDiagram
    autonumber
    participant U as Browser
    participant W as web
    participant A as api
    participant R as redis
    participant K as worker
    participant D as postgres
    participant L as Groq

    U->>W: Upload files
    W->>A: POST /api/documents
    A->>A: Check type, size, magic bytes
    A->>D: Insert documents (queued)
    A->>R: Enqueue one task per document
    A-->>W: 202 batch_id, document ids
    R->>K: Deliver task
    K->>D: Store page text
    K->>K: Split pages into invoices
    loop each invoice, a batch per task
        K->>L: Invoice text and schema
        L-->>K: JSON
        K->>K: Check schema and evidence
        K->>D: Store the invoice
    end
    K->>D: Validation errors and cross-checks
    K->>D: Embeddings, then done or needs_review
    loop every second
        U->>W: Poll progress
        W->>A: GET /api/batches/{id}
        A-->>W: Status and progress
    end
```

## 4. Pipeline stages

| Stage | Input | Output | On failure |
|---|---|---|---|
| Intake | Uploaded file | `documents` row, stored file, SHA-256 | Rejected with a 4xx and a reason |
| Ingest | Stored file | `document_pages` (text, method, OCR confidence) | `failed` with a reason code |
| Extract | Page text | `extractions`, `line_items`, per-field evidence | One repair retry; see below |
| Validate | Extractions | `validation_errors`, `cross_checks` | `failed` or retried, never silent |
| Index | Page text | `embeddings` (the full-text vector is a generated column) | Retried, then `needs_review` with a note |

Every stage writes its status and duration to `processing_history`. A run continues from the
last completed stage.

### Ingestion routing

```mermaid
%%{init: {'theme': 'neutral'}}%%
flowchart LR
    F[Stored file] --> C{Magic bytes match<br/>the extension?}
    C -- no --> X[failed: reason code]
    C -- PDF --> P{Page has at least<br/>30 characters?}
    P -- yes --> T[Digital text]
    P -- no --> O
    C -- "JPG, PNG, TIFF" --> O[Preprocess and OCR]
    C -- "XLSX, XLS, CSV" --> S[Spreadsheet parser]
    T --> G[document_pages]
    O --> G
    S --> G
```

Large PDFs are read page by page and committed in groups of 25.

### Extraction

```mermaid
%%{init: {'theme': 'neutral'}}%%
flowchart LR
    G[document_pages] --> K{Spreadsheet with<br/>recognised columns?}
    K -- yes --> R[Map columns by rule<br/>LLM only if ambiguous]
    K -- no --> S[Split into invoices<br/>by number and page markers]
    S --> L{Short invoice?}
    L -- yes --> F[One request]
    L -- no --> M[Header, totals and<br/>line-item passes, merged]
    F --> V[Schema check, one repair]
    M --> V
    V --> E[Evidence check:<br/>not in source means null]
    R --> P[Store a new version]
    E --> P
```

- Each invoice is stored as soon as it is extracted. A worker handles a batch of ten, then
  queues the next batch, so large files do not hit time limits or block other documents.
- If one invoice in a large file cannot be read, it is stored empty and flagged for review.
  If a file holds a single invoice, the document fails.
- When the model quota is used up the document fails with `LLM_RATE_LIMITED`; reprocessing
  continues with the invoices that are left.

## 5. Document status

```mermaid
%%{init: {'theme': 'neutral'}}%%
stateDiagram-v2
    direction LR
    [*] --> uploaded
    uploaded --> queued
    queued --> ingesting
    ingesting --> extracting
    extracting --> extracting: next batch
    extracting --> validating
    validating --> indexing
    indexing --> done
    indexing --> needs_review
    ingesting --> failed
    extracting --> failed
    validating --> failed
    indexing --> failed
    failed --> queued: reprocess
    needs_review --> queued: reprocess
    needs_review --> done: correction
    done --> [*]
```

A document goes to `needs_review` when any of its invoices has a validation error, two or more
warnings, or a value that could not be found in the source text, or when data may be missing
(a truncated sheet or a failed index).

## 6. Data model

Every column, key and index is listed in [database-schema.md](database-schema.md). The base
SQL is in [PLAN.md, section 6](PLAN.md); the second migration adds an invoice number within
the file (`invoice_index`) and a page range to each extraction.

```mermaid
%%{init: {'theme': 'neutral'}}%%
erDiagram
    documents ||--o{ document_pages : has
    documents ||--o{ extractions : "has invoices and versions"
    documents ||--o{ processing_history : logs
    documents ||--o{ embeddings : has
    documents ||--o{ cross_checks : "compared in"
    extractions ||--o{ line_items : contains
    extractions ||--o{ validation_errors : raises
    extractions ||--o{ corrections : "corrected by"
    extractions ||--o{ cross_checks : "compared in"
```

## 7. Search

| Mode | Method |
|---|---|
| Keyword | PostgreSQL full-text search over page text, plus partial invoice numbers and supplier names |
| Semantic | `all-MiniLM-L6-v2` embeddings of overlapping text chunks, cosine distance in pgvector |
| Hybrid | Reciprocal rank fusion of both lists |

Supplier and date filters apply to the invoice on the matching page. Only processed documents
are searched.

## 8. Reliability

- Tasks are acknowledged after they finish, so work held by a crashed worker is redelivered.
- Temporary errors (database, queue, model timeout or outage) retry with exponential backoff.
- Every task has a time limit, and a database lock allows one worker per document.
- A file that repeatedly crashes the worker is marked `failed` instead of looping.
- Failed documents can be reprocessed one at a time or all at once.

## 9. Security

See [security.md](security.md).

## 10. Scaling

The `api` service keeps no state apart from the loaded embedding model, and workers can be
added with `docker compose up --scale worker=N`. The model provider's rate limits are the
practical ceiling. Running on more than one host would require moving uploads from a local
volume to shared or object storage.
