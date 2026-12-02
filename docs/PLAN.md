# PLAN.md — AI-Powered Document Intelligence System (DocIntel)

Care Guide assessment. Deadline: 5 days from receipt of email. Author: Rokibul Islam.

---

## 1. Goal

Build a system that accepts PDF, JPG, PNG, TIFF, XLSX, XLS and CSV files, extracts text (digital parse / OCR / spreadsheet parse), extracts structured invoice data with an LLM, validates it, stores it, and exposes it through a REST API and a web UI with keyword and semantic search. Evaluate on a labeled dataset and report measured numbers.

## 2. Scope

In scope: Tasks 1–7 of the brief, cross-verification (PDF–PDF, PDF–Excel), all 9 deliverables.
Out of scope: multi-tenant billing, user management beyond a simple API-key/JWT auth, mobile UI.

## 3. Non-negotiable principles

1. Never invent values. Missing or uncertain fields are `null` with a reason.
2. Every extracted value must be traceable to source text (evidence snippet, page).
3. Every failure is recorded, visible, and reprocessable. No silent drops.
4. All heavy work (OCR, LLM, embeddings) runs in background workers.
5. Report only measured metrics. Failures are reported, not hidden.
6. No secrets in the repo.

## 4. Stack

| Layer | Choice |
|---|---|
| API | FastAPI (Python 3.11), Pydantic v2, SQLAlchemy 2, Alembic |
| Queue | Celery + Redis |
| DB | PostgreSQL 16 + pgvector |
| Digital PDF | PyMuPDF |
| OCR | Tesseract (pytesseract) + OpenCV preprocessing; optional PaddleOCR fallback |
| Spreadsheets | pandas, openpyxl, xlrd, chardet |
| LLM | Groq `openai/gpt-oss-120b` (fallback `openai/gpt-oss-20b`), JSON mode, temperature 0 |
| Embeddings | sentence-transformers `all-MiniLM-L6-v2` → pgvector |
| Frontend | Next.js (App Router) + Tailwind, light colorful design |
| Tests | pytest, httpx, pytest-asyncio; Playwright (smoke, optional) |
| Infra | Docker Compose (api, worker, redis, postgres, web) |

Design decisions to justify in `docs/design-decisions.md`: Python end-to-end over NestJS; pgvector over a separate vector DB; Celery over BullMQ; local OCR/embeddings for cost and privacy.

## 5. Architecture (summary)

```
Browser (Next.js)
   │ REST
FastAPI ── Postgres(+pgvector)
   │            ▲
   │ enqueue    │ persist
Redis ──► Celery worker: ingest → extract → validate → embed → cross-verify
                │
        Tesseract / PyMuPDF / pandas / Groq API
```

Document status machine: `uploaded → queued → ingesting → extracting → validating → indexing → done | needs_review | failed`.

## 6. Database schema (SQL)

```sql
CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE documents (
  id UUID PRIMARY KEY, filename TEXT NOT NULL, stored_path TEXT NOT NULL,
  file_type TEXT NOT NULL, mime TEXT, size_bytes BIGINT, sha256 CHAR(64) NOT NULL,
  page_count INT, status TEXT NOT NULL, progress INT DEFAULT 0,
  error TEXT, batch_id UUID, uploaded_at TIMESTAMPTZ DEFAULT now(),
  updated_at TIMESTAMPTZ DEFAULT now()
);
CREATE INDEX ON documents (status); CREATE INDEX ON documents (sha256);

CREATE TABLE document_pages (
  id BIGSERIAL PRIMARY KEY, document_id UUID REFERENCES documents ON DELETE CASCADE,
  page_no INT, sheet_name TEXT, method TEXT,            -- pdf_text | ocr | sheet
  text TEXT, ocr_confidence REAL, tsv tsvector
);
CREATE INDEX ON document_pages USING GIN (tsv);

CREATE TABLE extractions (
  id BIGSERIAL PRIMARY KEY, document_id UUID REFERENCES documents ON DELETE CASCADE,
  version INT DEFAULT 1, invoice_number TEXT, invoice_date DATE, supplier_name TEXT,
  customer_name TEXT, subtotal NUMERIC(18,2), tax NUMERIC(18,2), total NUMERIC(18,2),
  currency CHAR(3), field_meta JSONB,                    -- confidence, evidence, page per field
  raw_llm_json JSONB, model TEXT, is_current BOOLEAN DEFAULT true,
  created_at TIMESTAMPTZ DEFAULT now()
);
CREATE INDEX ON extractions (invoice_number); CREATE INDEX ON extractions (supplier_name);
CREATE INDEX ON extractions (invoice_date);

CREATE TABLE line_items (
  id BIGSERIAL PRIMARY KEY, extraction_id BIGINT REFERENCES extractions ON DELETE CASCADE,
  line_no INT, description TEXT, quantity NUMERIC(18,4), unit_price NUMERIC(18,4), amount NUMERIC(18,2)
);

CREATE TABLE validation_errors (
  id BIGSERIAL PRIMARY KEY, extraction_id BIGINT REFERENCES extractions ON DELETE CASCADE,
  rule TEXT, severity TEXT, field TEXT, message TEXT, resolved BOOLEAN DEFAULT false,
  created_at TIMESTAMPTZ DEFAULT now()
);

CREATE TABLE corrections (
  id BIGSERIAL PRIMARY KEY, extraction_id BIGINT REFERENCES extractions,
  field TEXT, old_value TEXT, new_value TEXT, corrected_by TEXT, created_at TIMESTAMPTZ DEFAULT now()
);

CREATE TABLE processing_history (
  id BIGSERIAL PRIMARY KEY, document_id UUID REFERENCES documents ON DELETE CASCADE,
  stage TEXT, status TEXT, duration_ms INT, detail JSONB, error TEXT, created_at TIMESTAMPTZ DEFAULT now()
);

CREATE TABLE embeddings (
  id BIGSERIAL PRIMARY KEY, document_id UUID REFERENCES documents ON DELETE CASCADE,
  chunk_no INT, chunk_text TEXT, embedding vector(384)
);
CREATE INDEX ON embeddings USING hnsw (embedding vector_cosine_ops);

CREATE TABLE cross_checks (
  id BIGSERIAL PRIMARY KEY, doc_a UUID REFERENCES documents, doc_b UUID REFERENCES documents,
  match_key TEXT, result TEXT, differences JSONB, created_at TIMESTAMPTZ DEFAULT now()
);
```

## 7. Pipelines

**Router**: detect by magic bytes + extension; reject mismatches.

**Digital PDF**: PyMuPDF per page. If page text < 30 chars → rasterize at 300 DPI → OCR (hybrid). Large PDFs (≈1000 pages): process page-by-page in chunks of 25, stream results, store per-page rows, update progress.

**Image / TIFF**: Pillow/OpenCV: EXIF rotate → grayscale → denoise → deskew → adaptive threshold → upscale if < 200 DPI → Tesseract (`--psm 6` then retry `--psm 4`). Multi-frame TIFF split. Store mean confidence per page. Confidence < 60 → flag `low_quality_scan`.

**Spreadsheet**: all sheets; header-row detection; drop empty rows/cols; normalize headers; CSV encoding (chardet) + delimiter sniffing; XLS via xlrd; cap rows with a clear message. Spreadsheet rows may be invoices themselves (one row = line item) → `spreadsheet_extractor` maps columns by fuzzy header match, LLM fallback only when headers are ambiguous.

**Corrupt files**: open in try/except; zero-byte, truncated, password-protected, wrong extension → `failed` with a reason code.

## 8. Extraction

- Prompt and JSON schema in `PROMPT.md`.
- Long documents: chunk by page, extract header fields from first pages + last page (totals), line items across all pages, merge.
- Output per field: `{value, confidence, evidence, page}`.
- Post-check: numeric/date/invoice-number values must appear (normalized) in source text, otherwise set null and add `unverified_value` flag.
- Retry once on invalid JSON with a repair prompt; then mark `failed`.

## 9. Validation rules

| Rule ID | Check | Severity |
|---|---|---|
| R01 | Required fields present (invoice_number, date, supplier, total) | error |
| R02 | Customer, currency, tax present | warning |
| R03 | Numbers parse, non-negative (credit notes explicit) | error |
| R04 | Date valid, not in the far future, within sane range | error |
| R05 | Currency is valid ISO 4217 | warning |
| R06 | Σ line amounts ≈ subtotal (tol 0.01 × n_lines or 0.5%) | error |
| R07 | subtotal + tax ≈ total (tol 0.01) | error |
| R08 | qty × unit_price ≈ line amount | warning |
| R09 | Tax rate plausible (0–30%) | warning |
| R10 | Duplicate: same supplier+invoice_number | error |
| R11 | Duplicate: same file sha256 | error |
| R12 | Near-duplicate: same supplier+total+date, different number | warning |
| R13 | Low OCR confidence / low LLM confidence | warning |
| R14 | Cross-doc mismatch (PDF vs Excel) | error |

`needs_review` if any error, or ≥ 2 warnings, or any unverified value.

## 10. API contract

```
POST   /api/documents                multipart, multiple files → 202 {batch_id, documents:[{id,status}]}
GET    /api/documents                ?status=&supplier=&invoice_number=&from=&to=&needs_review=&page=&size=
GET    /api/documents/{id}           metadata, status, progress, history
GET    /api/documents/{id}/result    extraction + line items + validation errors
GET    /api/documents/{id}/text      page texts
GET    /api/documents/{id}/file      original file (auth)
PATCH  /api/documents/{id}/result    {field: value,...} → logs correction, re-runs validation
POST   /api/documents/{id}/reprocess
POST   /api/jobs/reprocess-failed
GET    /api/search                   ?q=&mode=keyword|semantic|hybrid&supplier=&from=&to=
GET    /api/batches/{id}             aggregate progress
GET    /api/health
```

Errors: consistent `{error: {code, message, detail}}`. Upload limits: 50 MB/file, 20 files/request, allowlisted types.

## 11. Frontend

Pages: `/` upload + batch progress, `/documents` list + filters, `/documents/[id]` split view (source left, fields right, errors inline, editable), `/review` queue, `/search`. Polling every 1 s on the upload and document pages, 2 s on lists (SSE optional). Light, colorful design with CSS animations, system font, generous whitespace.

## 12. Security checklist

- [ ] Magic-byte validation, extension allowlist, size limits
- [ ] Random stored filenames, files outside web root, no path traversal
- [ ] API key or JWT on all endpoints, constant-time compare
- [ ] Rate limiting (slowapi), CORS allowlist
- [ ] Parameterized queries only (SQLAlchemy), no string-built SQL
- [ ] Zip/decompression-bomb and page-count guards, per-task time limits
- [ ] PII-safe logs (no document text in logs)
- [ ] Secrets in `.env`, `.env.example` committed, `.gitignore` verified
- [ ] Non-root containers, pinned dependencies
- [ ] LLM prompt-injection guard: document text is data, never instructions; output validated against schema

## 13. Testing matrix

| Area | Tests |
|---|---|
| Ingestion | digital PDF, mixed PDF, scanned PDF, JPG/PNG/TIFF multi-frame, noisy/rotated image, empty file, truncated PDF, password PDF, wrong extension |
| Spreadsheet | multi-sheet XLSX, XLS, CSV (utf-8, utf-16, `;` delimiter), empty sheet, merged headers |
| OCR | known text image → WER/CER threshold, low-quality flag |
| Extraction | mocked LLM (fixtures) for determinism; null-on-missing; hallucination guard; invalid JSON repair |
| Validation | each rule R01–R14, tolerance edges, duplicate detection |
| API | upload, status, result, search, correction, reprocess, auth failure, oversize, bad type |
| Failure | worker crash → retry, LLM timeout/429 → backoff, DB down → clean error |
| Integration | docker compose end-to-end on 5 sample files |

Target: ≥ 80% coverage on `ingestion/`, `extraction/`, `validation/`.

## 14. Evaluation protocol

Dataset (`eval/dataset/`, 60–100 docs): synthetic invoices rendered to digital PDF, scanned PDF, JPG/PNG (clean, noisy, rotated, low-res), TIFF, XLSX, CSV; plus a few public/real samples; plus injected defects (wrong totals, missing fields, duplicates) and corrupt files. Ground truth in `labels.json`.

Metrics (all measured by `eval/run_eval.py`, written to `eval/results/`):

- Field-level accuracy (exact; numeric tolerance 0.01; normalized dates/strings)
- Line-item precision / recall / F1
- Null-correctness (missing fields correctly left null; hallucination rate)
- Validation precision / recall on injected defects
- Processing time per file type (mean, p50, p95), pages/sec on the large PDF
- Document success rate and failure rate (by reason)
- 1000-page PDF stress test: wall time, peak memory

Report in `eval/evaluation-report.md` with tables, failure analysis, and limitations.

## 15. Schedule

### Day 1 — Foundation + ingestion
- [x] Repo, Docker Compose, env, Alembic migration for schema
- [x] Upload endpoint, file validation, storage, `documents` rows
- [x] Router + PDF, image/TIFF, spreadsheet, corrupt-file handlers
- [x] Celery worker skeleton, status updates
- Done when: every sample file type produces page text rows; corrupt files end `failed` with reason.

### Day 2 — Extraction + workers
- [x] LLM client (retry, backoff, timeout), prompts, schema, repair step
- [x] Chunking + merge for long docs, evidence post-check
- [x] Spreadsheet extractor
- [x] Persistence of extractions/line items, processing history
- Done when: upload → `done` with JSON in DB for all types.

### Day 3 — Validation, search, corrections
- [x] Rules R01–R14, duplicates, cross-verification
- [x] Result/list/correction/reprocess/reprocess-failed endpoints
- [x] Embeddings + keyword (tsvector) + semantic + hybrid search
- Done when: every endpoint in §10 works from curl.

### Day 4 — Frontend + hardening + dataset
- [x] Next.js pages in §11
- [x] Auth, rate limit, limits, security checklist
- [x] Eval dataset generator + labels
- Done when: full flow works in the browser.

### Day 5 — Tests, eval, docs, submission
- [x] Test suite green, coverage report saved
- [x] Run evaluation, write report
- [ ] README, architecture diagram, schema diagram (monochrome), design decisions, security notes, AI disclosure
- [ ] Record 5–8 min walkthrough
- [ ] Fresh-clone `docker compose up` test
- [ ] Send email (Reply All) with buffer

Cut order if late: PaddleOCR fallback → hybrid search → SSE → UI polish. Never cut: tests, evaluation, README, disclosure.

## 16. Deliverables checklist

- [ ] Git repo
- [x] README + setup
- [x] Architecture diagram + DB schema
- [x] Working API + frontend
- [x] PDF / image / Excel / CSV pipelines
- [x] Automated tests + results (`results/test-results.md`)
- [x] Evaluation report with real numbers
- [ ] Recorded walkthrough
- [ ] AI prompts + AI-assisted development disclosure

## 17. Application documents checklist

- [ ] Updated CV (name "Rokibul Islam"; education with institution, subject, year, result; work experience only if real; one page)
- [ ] Portfolio (3–4 projects + this repo + demo video)
- [ ] Reference 1: academic supervisor / department head, official institutional email
- [ ] Reference 2: former HR manager/representative, official organizational email
- [ ] Both references informed and agreed
- [ ] Reply All on the original email; `apply@careguidebd.com` retained
- [ ] Links tested in an incognito window

## 18. Risks

| Risk | Mitigation |
|---|---|
| Groq rate limits | Backoff, queue concurrency cap, mocked LLM in tests, cache by file hash |
| Poor OCR on noisy scans | Preprocessing, retry PSM modes, confidence flag, route to review |
| 1000-page PDF memory/time | Page chunking, streaming, per-page rows, worker time limits |
| LLM hallucination | Null rules, evidence check, schema validation, temperature 0 |
| Time overrun | Cut order in §15 |
