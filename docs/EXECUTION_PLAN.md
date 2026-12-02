# EXECUTION_PLAN.md — DocIntel build order

Derived from PLAN.md, CLAUDE.md, AGENT.md, PROMPT.md and the brief (Ai Engineer Task 1.3.pdf).
PLAN.md stays the source of truth for scope. This file says what to build, in what order,
how to check each step, and which decisions are still open.

Notation: each step lists **Files**, **Depends on**, **Verify** (the command that proves it
works) and **Done** (the acceptance condition). Time budgets are planning targets, not
measurements.

---

## Status (2026-11-28)

| Item | State |
|---|---|
| Pre-flight | Done, except the first git commit (the author handles git and the push) |
| Day 1: foundation and ingestion | Done |
| Day 2: extraction | Done, including splitting files with many invoices (D1) |
| Day 3: validation, API, search | Done |
| Day 4: web interface, hardening, dataset generator | Done |
| Day 5: evaluation run, stress tests, test, evaluation and schema documents | Done (2026-11-29) |
| Day 5: AI disclosure | Drafted; the author completes it |
| Day 5: fresh-clone test, walkthrough, submission | Not started |

Decisions: D1 many invoices per file (split by number and page markers). D2 API key. D3 store
and flag duplicates. D4 `error_code` column added. D6 `openai/gpt-oss-120b` with
`openai/gpt-oss-20b` as fallback. D5 (real sample invoices) is still open.

---|---|
| Pre-flight 0.1, 0.2, 0.4, 0.5 | Done |
| Pre-flight 0.3 | `git init` and `.gitignore` done; first commit waits for a git name and email |
| Day 1 (1.1 to 1.5) | Done; gate passed against the running stack |
| Day 2 | Waits on D1 (multi-invoice files) and D6 (LLM model) |

---

## 0. Pre-flight (before Day 1, about 1.5 h)

| # | Step | Why |
|---|---|---|
| 0.1 | ~~Rename the four doc files to `CLAUDE.md`, `PLAN.md`, `AGENT.md`, `PROMPT.md`~~ **Done** | The docs refer to the upper-case names. Windows ignores case but git, Linux and Docker do not. |
| 0.2 | ~~Move the brief PDF to `docs/brief.pdf`~~ **Done** (git-ignored, in case it is confidential) | Keeps the repo root clean |
| 0.3 | `git init`, add `.gitignore` (Python, Node, `.env`, `uploads/`, `eval/dataset/`, `eval/results/*.tmp`), first commit | Deliverable 1. `.gitignore` must exist before any `.env`. |
| 0.4 | Install Docker Desktop (WSL2 backend) and confirm `docker compose version` | All runtime work happens in containers. Tesseract on Windows is not needed. |
| 0.5 | Get a Groq API key and **check the rate and daily-token limits for your tier** on `llama-3.3-70b-versatile` | This is the biggest outside risk (see §8). The limits decide the eval dataset size and the 1000-page strategy. |
| 0.6 | Resolve the open decisions in §9 (D1 most of all) | D1 changes the extraction design |

---

## 1. Day 1: foundation and ingestion

Goal: every supported file type yields `document_pages` rows, and corrupt files end in
`failed` with a reason code.

### 1.1 Scaffold and infrastructure (about 2 h)
- **Files:** `docker-compose.yml`, `backend/Dockerfile`, `backend/pyproject.toml` (pinned deps, ruff, pytest config), `.env.example`, `backend/app/main.py`, `backend/app/core/config.py` (pydantic-settings, all env vars from CLAUDE.md), `backend/app/core/logging.py` (structured JSON, `document_id` and `stage` fields, no text), `backend/app/core/errors.py` (typed exceptions with reason codes plus the `{"error":{code,message,detail}}` handler)
- Compose services: `postgres` (`pgvector/pgvector:pg16`), `redis:7`, `api`, `worker` (same image, different command). Add `web` on Day 4.
- Dockerfile: `python:3.11-slim`, apt `tesseract-ocr tesseract-ocr-eng libgl1`, a non-root user, and the CPU-only torch wheel. Download the MiniLM model at build time so the worker does not fetch it at runtime.
- **Verify:** `docker compose up --build`, then `curl localhost:8000/api/health` returns `{"status":"ok", db, redis}`
- **Done:** all four containers are healthy, and health reports both DB and Redis.

### 1.2 Database models and migration (about 1.5 h)
- **Files:** `backend/app/db/session.py`, `backend/app/db/models.py`, `backend/alembic.ini`, `backend/app/db/migrations/versions/0001_initial.py`
- Match PLAN.md §6 exactly, with these details settled now:
  - `document_pages.tsv`: a **generated column** `to_tsvector('simple', coalesce(text,''))` STORED, so no trigger is needed.
  - Add `documents.error_code TEXT`, which keeps the reason code apart from the human-readable message. Note this in design-decisions.
  - Status values: a Python `StrEnum` plus a DB `CHECK` constraint.
- **Verify:** `docker compose exec api alembic upgrade head`, then `\d+` in psql shows every table, the hnsw index and the GIN index.
- **Done:** the migration runs up and down cleanly.

### 1.3 Upload endpoint (about 2 h)
- **Files:** `backend/app/api/documents.py` (POST only for now), `backend/app/core/security.py` (API-key dependency, `hmac.compare_digest`), `backend/app/ingestion/filetype.py` (magic bytes plus extension allowlist)
- Stream to disk in chunks and abort once `MAX_UPLOAD_MB` is passed. Compute the sha256 while streaming. Store files as `UPLOAD_DIR/<uuid4>.<ext>`. Reject an extension/magic mismatch with 415. Allow at most `MAX_FILES_PER_REQUEST`. One `batch_id` per request. Create rows as `uploaded` then `queued`, enqueue the task, and return 202.
- **Tests:** `tests/api/test_upload.py` covers the happy path for multiple files, 401, 413 oversize, 415 wrong type, 415 extension mismatch, 422 no files, and too many files.
- **Done:** the API tests pass, and an upload creates rows and a queued Celery task.

### 1.4 Ingestion pipelines (about 4 h, the core of Day 1)
- **Files:** `ingestion/router.py`, `ingestion/pdf.py`, `ingestion/image_preprocess.py`, `ingestion/ocr.py`, `ingestion/spreadsheet.py`, `ingestion/corrupt.py`
- Shared output type: `PageText(page_no, sheet_name, method, text, ocr_confidence)`, yielded **as a generator** so large PDFs stream.
- `pdf.py`: PyMuPDF, page by page. If a page has fewer than 30 chars, rasterize it at 300 DPI and OCR it. Commit every 25 pages and update `progress`. Detect `doc.needs_pass` and raise `PASSWORD_PROTECTED`. Add a page-count guard (`MAX_PDF_PAGES`, default 2000).
- `image_preprocess.py`: EXIF transpose, grayscale, denoise, deskew (minAreaRect), adaptive threshold, and upscale when below 200 DPI. Split TIFF frames with `ImageSequence`. Apply the Pillow `MAX_IMAGE_PIXELS` decompression-bomb guard.
- `ocr.py`: `image_to_data` with `--psm 6`. If mean confidence is below the threshold, retry with `--psm 4` and keep the better result. Return text and mean confidence.
- `spreadsheet.py`: openpyxl/xlrd/pandas over all sheets. Header row = the first row with at least 50% non-empty string cells. Drop empty rows and columns. For CSV, use chardet then `csv.Sniffer` with a fallback list `, ; \t |`. Apply a row cap with a recorded message. Return both the text rendering (for search/LLM) and a `DataFrame` (for `spreadsheet_extractor`).
- `corrupt.py`: zero-byte, truncated, password-protected and unreadable files map to reason codes.
- **Fixtures:** `backend/tests/fixtures/make_fixtures.py` generates small files: a digital PDF (reportlab), a scanned PDF, PNG/JPG (clean, rotated, noisy), a 3-frame TIFF, multi-sheet XLSX, XLS, CSV (utf-8, utf-16, `;`), empty, truncated and password-protected PDFs, and a `.pdf` that is really a PNG. Generate fixtures with the script instead of committing binaries, except an `.xls`, which needs a committed sample or `xlwt`.
- **Tests:** `tests/unit/test_ingestion_pdf.py`, `_image.py`, `_spreadsheet.py`, `_corrupt.py`, plus an OCR CER check on a known-text image.
- **Verify:** `docker compose exec api pytest backend/tests/unit -q`

### 1.5 Worker skeleton (about 1.5 h)
- **Files:** `workers/celery_app.py`, `workers/tasks.py`, `workers/pipeline.py` (the stage runner)
- One `process_document` task that runs the stages in order. Each stage goes through a `run_stage(doc, stage, fn)` wrapper that sets the status, times the stage, writes `processing_history`, and on an exception records `error_code` and ends in `failed`. The task has `soft_time_limit`, `autoretry_for=(TransientError,)`, `retry_backoff=True` and `max_retries=3`, plus `acks_late=True` and `worker_prefetch_multiplier=1`.
- Day 1 stages: ingest only, then stop with status `done`. Later days add the other stages.
- **Day 1 gate:** upload one fixture of each type through curl. Every valid file has page rows, every corrupt file is `failed` with `error_code`, and every file has `processing_history` rows. Commit.

---

## 2. Day 2: extraction

Goal: upload ends with structured JSON in the DB for every type, using a mocked LLM in tests.

### 2.1 Schema and prompts (about 1 h)
- **Files:** `extraction/schema.py` (Pydantic models for C3; `FieldValue{value, confidence, evidence, page, note}`; `Decimal` for money), `extraction/prompts.py` (C1, C2, C4 variants, C5 and C6, copied verbatim from PROMPT.md)
- Document text goes inside `<document_text>` delimiters and is never formatted into the system prompt.

### 2.2 LLM client (about 1.5 h)
- **Files:** `extraction/llm.py`
- Groq SDK with `response_format={"type":"json_object"}`, `temperature=0`, `max_tokens` bounded, and a timeout. Use tenacity for exponential backoff with jitter on 429/5xx/timeout, and honour `Retry-After`. Raise `LLM_TIMEOUT`, `LLM_RATE_LIMITED` or `LLM_INVALID_JSON`.
- **Response cache** keyed by `sha256(model + prompt_version + text)` in Redis. This protects the Groq quota during dev and eval re-runs. It counts as a mitigation already listed in PLAN.md §18.
- Add a process-wide concurrency cap (a Celery queue `llm` with concurrency 1 to 2, or a Redis semaphore).

### 2.3 Extract, repair, chunk and merge (about 3 h)
- **Files:** `extraction/extract.py`, `extraction/merge.py`, `extraction/evidence.py`
- Parse the response, then validate it with Pydantic. On failure, send one repair prompt (C5). If that also fails, raise `LLM_INVALID_JSON` and the document is `failed`.
- Short documents (6 pages or fewer): one full pass. Long documents: a header pass (pages 1 to 3), a totals pass (last 2 pages), and line-item passes over chunks of 6 pages or fewer. The merge applies the C4 conflict rule and drops repeated table header rows.
- `evidence.py`: normalize the source text and the values (strip separators and currency symbols, unify date formats, casefold). Any numeric, date or invoice-number value not found in the source is set to null and gets the `unverified_value` flag in `field_meta`. Also check that `evidence` is a substring of the page text.
- `document_is_invoice=false` sends the document to `needs_review` with that note. `multiple_invoices_detected` is stored in `field_meta` (see D1).

### 2.4 Spreadsheet extractor (about 1.5 h)
- **Files:** `extraction/spreadsheet_extractor.py`
- Fuzzy header match (rapidfuzz, threshold about 85) to the canonical fields. Call the LLM (C6) only when a required column is unmapped or two columns map to the same field. Evidence = `sheet!cell` reference plus the cell text.

### 2.5 Persistence and pipeline wiring (about 1 h)
- Write `extractions` (version 1, `is_current`), `line_items`, `field_meta`, `raw_llm_json` and `model`. Pipeline: ingest, extract, then `done` (validation comes on Day 3).
- **Tests:** `tests/unit/test_extraction.py` with LLM fixtures under `tests/fixtures/llm/` covering: a happy path; missing field stays null; hallucinated total rejected; invalid JSON repaired; invalid twice gives `failed`; 429 then success; timeout; a merge conflict within 0.1 gives null plus `conflicting_values`; spreadsheet fuzzy mapping; ambiguous mapping calls C6; and a prompt-injection string in the text has no effect. `tests/failure/test_llm_failures.py`. Add one `@pytest.mark.live` test.
- **Day 2 gate:** upload the fixture set with the real key, and every valid type has an extraction row. Coverage on `extraction/` is at least 80%. Commit.

---

## 3. Day 3: validation, API and search

Goal: every endpoint in PLAN.md §10 works from curl.

### 3.1 Validation rules (about 2.5 h)
- **Files:** `validation/rules.py` (pure functions, `Decimal`, tolerance from settings), `validation/decide.py`, `validation/duplicates.py`, `validation/crossverify.py`
- Each rule returns `list[ValidationIssue(rule, severity, field, message)]`. R10 to R12 need a DB lookup, so they live in `duplicates.py` and `rules.py` stays I/O-free.
- R06 tolerance: `max(0.01 × n_lines, 0.5% × subtotal)`. PLAN.md says "or", so this is the interpretation; record it in design-decisions.
- R04: the date must fall between 2000-01-01 and today + 30 days (configurable).
- R13: OCR confidence below `OCR_MIN_CONFIDENCE`, or any field confidence below 0.6.
- `decide.py` implements the policy in AGENT.md Part 2.
- Cross-verify (R14): after extraction, find other documents with the same normalized invoice number and supplier. Compare total, subtotal, tax, date, line count and line amounts. Write `cross_checks` rows, add R14 to both documents on any mismatch, and record a warning when there is no counterpart (as AGENT.md specifies).
- **Tests:** `tests/unit/test_validation.py` has pass, fail and edge cases (exactly at tolerance, and tolerance + 0.01) for R01 to R14. `test_crossverify.py` covers PDF–PDF and PDF–Excel.

### 3.2 Remaining endpoints (about 2.5 h)
- **Files:** `api/documents.py`, `api/corrections.py`, `api/jobs.py`, `api/batches.py`, `api/search.py`, `api/schemas.py`
- List filters join the current extraction. Paginate with `page` and `size` (max 100).
- `PATCH /result` runs in one transaction: write `corrections` rows, copy the current extraction and its line items to version N+1, apply the changes, mark the old version `is_current=false`, and re-run validation synchronously (it is cheap and pure). Corrected values carry evidence `"manual_correction"` and are not counted as unverified.
- `/reprocess` resets the status and re-enqueues the document. `/jobs/reprocess-failed` re-enqueues every `failed` document and returns the count.
- `/file` streams the stored file with the right content type. Requests are authenticated, and the path comes from the DB, never from user input.
- **Tests:** `tests/api/test_*.py` for every endpoint, including 404, 422 and 401.

### 3.3 Search (about 2.5 h)
- **Files:** `search/embeddings.py`, `search/keyword.py`, `search/semantic.py`, `search/hybrid.py`
- Index stage in the worker: chunk the page text (about 500 tokens with overlap), embed in batches, and insert `embeddings` rows. On failure, retry; if that fails, end in `needs_review` with a note (AGENT.md).
- Keyword: `websearch_to_tsquery('simple', q)` over `document_pages.tsv`, ranked with `ts_rank_cd`, plus `ILIKE` on invoice number and supplier, with the filters applied.
- Semantic: embed the query in the API process (the model is small; load it once at startup) and use the cosine operator `<=>` with filters.
- Hybrid: RRF with k=60 over the top 50 of each.
- **Tests:** seed 5 to 10 documents and assert ranking and filter behavior.
- **Day 3 gate:** a curl script `scripts/demo.sh` exercises every endpoint. The full pipeline runs upload, ingest, extract, validate, index, then `done` or `needs_review`. Commit.

---

## 4. Day 4: frontend, hardening and dataset

### 4.1 Frontend (about 4 h)
- **Files:** `frontend/` (Next.js App Router, TypeScript, Tailwind)
- **Auth design:** the browser never holds the API key. Server components call FastAPI with the key from server env. Uploads and PATCH go through Next.js route handlers (`app/api/...`) that proxy and add the key. The source file viewer fetches `/file` through the proxy, so `<iframe>`/`<img>` work without exposing the key.
- Pages: `/` (drag-drop multi-upload, per-file progress, batch progress polled every 2 s), `/documents` (table plus filters), `/documents/[id]` (source on the left, editable fields on the right with evidence, errors inline, history), `/review`, `/search` (mode toggle).
- Style: originally monochrome; changed on 2026-12-01 to a colorful design at the author's request (see design decisions).
- **Verify:** `npm run lint && npm run build`, then manually run the full flow in the browser.

### 4.2 Security hardening (about 1.5 h)
- slowapi rate limits (stricter on upload), CORS allowlist from `ALLOWED_ORIGINS`, non-root containers in all images, and pinned versions. Add a log-hygiene test that runs a pipeline with `caplog` and asserts that no page text or key appears.
- Work through PLAN.md §12 item by item and write `docs/security.md` with how each item was verified.

### 4.3 Eval dataset generator (about 2 h)
- **Files:** `eval/generate_dataset.py`, following prompt D1 with `--n` and `--seed`.
- Add `--large-pdf` to build the 1000-page PDF, with its structure per D1.
- **Sizing:** pick N from the Groq daily token budget checked in 0.5. Estimate the tokens per document by running 3 documents once, then size the set to fit with room for one re-run.
- **Day 4 gate:** the full flow works in the browser, and the dataset is generated with `labels.json`. Commit.

---

## 5. Day 5: tests, evaluation, docs and submission

| Order | Step | Verify |
|---|---|---|
| 5.1 | Fill coverage gaps and run the full suite with coverage, saved to `results/test-results.md` (raw output pasted) | `pytest -q --cov=app --cov-report=term-missing` |
| 5.2 | `eval/run_eval.py` (prompt D2) against the running stack, writing `metrics.json` and `per_document.csv` | The files exist and the numbers come from this run |
| 5.3 | Run the 1000-page stress test. Record wall time and the worker's peak RSS (`docker stats` sampling or `resource.getrusage` in the worker) | `eval/results/stress.json` |
| 5.4 | `eval/evaluation-report.md` from the results files only (prompt D3) | Every number traces to a results file |
| 5.5 | `docs/architecture.md` and `docs/database-schema.md` with monochrome diagrams (Mermaid), `docs/design-decisions.md`, `docs/ai-disclosure.md` (Part E, filled in honestly) | |
| 5.6 | README (prompt D4). Run every command in it | |
| 5.7 | Fresh clone into a new folder, `cp .env.example .env`, add the key, `docker compose up --build`, run `scripts/demo.sh` | Works with no manual steps |
| 5.8 | Record the 5 to 8 minute walkthrough: upload a mixed batch, progress, a review item, a correction, search, the failed-job reprocess, the eval report | |
| 5.9 | Tag `v1.0`, push, and send the email (PLAN.md §17 checklist) with buffer time | |

---

## 6. Critical path and slack

```
0 → 1.1 → 1.2 → 1.3 → 1.4 → 1.5 → 2.1 → 2.2 → 2.3 → 2.5 → 3.1 → 3.2 → 4.1 → 5.2 → 5.4 → 5.7 → 5.9
                              ↘ 2.4 (spreadsheet extractor; can slip within Day 2)
                                            ↘ 3.3 search (independent of 3.1/3.2)
                                                          ↘ 4.3 dataset (can start any time after 1.4)
```

- The dataset generator (4.3) depends only on reportlab and Pillow. If Day 2 or 3 finishes early, start it then, because eval is the deliverable most often run short of time.
- Cut order (PLAN.md §15): PaddleOCR fallback, then hybrid search, then SSE, then UI polish. Never cut tests, eval, README or disclosure.

## 7. Daily end-of-day routine (AGENT.md review loop)

1. `ruff check backend && ruff format --check backend`, and `npm run lint` from Day 4.
2. Full `pytest`, with output kept for the handoff note.
3. Run the day's gate from above.
4. `git diff --cached | grep -iE "gsk_|api_key=|password"`: a secrets scan before commit.
5. Tick the PLAN.md §15 checkboxes and note any cut.

## 8. Risks not covered in PLAN.md §18

| Risk | Impact | Mitigation |
|---|---|---|
| **Groq daily token cap** vs a 1000-page PDF plus an 80-document eval | Eval cannot finish, or the stress test burns the quota | Response cache (2.2), measure tokens per document early, size N to the budget, run the stress test LLM stage once, and report the ingest and LLM timings separately |
| Docker image size (torch plus Tesseract) | Slow builds and a slow fresh-clone test | CPU torch wheel, model baked into one layer, `.dockerignore` |
| API and worker both load MiniLM | Memory | Acceptable at about 100 MB. Alternatively, embed queries through a short worker call (not recommended, because it adds latency) |
| `.xls` fixtures hard to generate | Gap in the test matrix | Commit one tiny `.xls`, or generate it with `xlwt` in the fixture script |
| Windows line endings in shell scripts | `scripts/*.sh` breaks in the container | `.gitattributes` with `*.sh text eol=lf` |

## 9. Open decisions (answer before the step listed)

D2, D3 and D4 were built with their recommended defaults on Day 1.

| ID | Question | Recommended default | Needed by |
|---|---|---|---|
| **D1** | The brief says PDFs are about 1000 pages. Is that **one invoice spanning many pages**, or **many invoices in one file**? Prompt C1 rule 11 keeps only the first invoice, which would drop nearly everything in a multi-invoice batch file. | Support both: split the document into invoice segments by detecting a new invoice header per page (a regex on "Invoice No/#" plus an LLM confirmation only when unclear), then extract per segment. **This adds scope (a parent/child document or an `invoice_index` on extractions), so it needs your approval under CLAUDE.md rule 9.** | 2.3 |
| D2 | Auth: API key or JWT? | Static API key (simpler; PLAN.md allows it) | 1.3 |
| D3 | Should an exact sha256 duplicate upload be stored and flagged (R11), or rejected at upload? | Store and flag R11, so the user sees the duplicate in review | 1.3 |
| D4 | Does `documents.error_code` count as a schema change? | Add it and note it in design-decisions | 1.2 |
| D6 | `llama-3.3-70b-versatile` is not available to the project's Groq key. Which model? Tested for JSON mode: `openai/gpt-oss-120b`, `openai/gpt-oss-20b`, `qwen/qwen3.8-27b`. Each reports 8,000 tokens per minute and 1,000 requests per day | `openai/gpt-oss-120b`, confirmed by comparing extraction accuracy on a few documents | 2.2 |
| D5 | Real or public invoice samples for the eval ("a few public/real samples") | 3 to 5 public-domain sample invoices with hand-written labels | 4.3 |
