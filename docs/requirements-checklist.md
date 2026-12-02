# Requirements checklist

Every requirement in the assessment brief, where it is met, and how it was checked. Figures are
from the runs of 2026-12-02: [test results](../results/test-results.md) (540 tests, all
passing) and the [evaluation report](../eval/evaluation-report.md) (80 labelled documents).

## Scenario

| Requirement | Status | Where | Checked by |
|---|---|---|---|
| Invoices, receipts, scanned PDFs, images, Excel and CSV | Met | [Pipelines](pipelines.md) | Evaluation covers all 10 formats |
| PDFs of about 1000 pages | Met | Streamed page by page, split into invoices, extracted in batches of 10 per task | Stress test: 1000 pages, 769 invoices, 104.6 s with the model replaced |
| PDF to PDF cross-verification | Met | Rule R14, `backend/app/validation/crossverify.py` | `failure/test_cross_documents.py`; R14 recall 4 of 4 in the evaluation |
| PDF to Excel cross-verification | Met | Rule R14 compares invoices with ledgers (XLSX, XLS, CSV) | Same; [screenshot](screenshots/cross-check.png) |

## Tasks

| Task | Requirement | Status | Where | Checked by |
|---|---|---|---|---|
| 1 | Accept multiple PDF, JPG, PNG, TIFF, XLSX, XLS, CSV files | Met | Up to 20 files per upload, magic bytes checked | `api/test_upload.py`, `unit/test_filetype.py` |
| 1 | Text from digital PDFs | Met | PyMuPDF, `ingestion/pdf.py` | `unit/test_ingestion_pdf.py` |
| 1 | OCR for scans and images | Met | OpenCV cleanup + Tesseract, `ingestion/ocr.py` | `unit/test_ocr.py`, `unit/test_ingestion_image.py`; OCR stress 100 pages |
| 1 | Structured spreadsheet data | Met | `ingestion/spreadsheet.py`, `extraction/spreadsheet_extractor.py` | `unit/test_ingestion_spreadsheet.py`, `unit/test_spreadsheet_extractor.py`; 100% field accuracy on XLSX, XLS, CSV |
| 1 | Multi-page PDFs, multiple sheets | Met | Per-page routing; every sheet read | Tests above; `batch_*` files in the evaluation |
| 1 | Poor image quality | Met | Upscaling, denoising, background flattening, deskew, second OCR mode | Noisy, rotated and low-resolution formats in the evaluation |
| 1 | Corrupted files | Met | Typed reason codes; document ends `failed`, reprocessable | 5 broken files in the evaluation, all ended as expected |
| 2 | Invoice number, date, supplier, customer, subtotal, tax, total, currency, line items | Met | `extraction/`, JSON schema in [PROMPT.md](PROMPT.md) | `unit/test_extraction.py`; 99.4% header field accuracy, line item F1 99.0% |
| 2 | Structured JSON | Met | `GET /api/documents/{id}/result` | `api/test_documents_api.py` |
| 2 | Missing or uncertain values not invented | Met | Null with a note; values not found in the source are removed and flagged | `unit/test_extraction.py`; 0 invented of 4 empty fields |
| 3 | Missing fields | Met | R01, R02 | `unit/test_validation.py` |
| 3 | Incorrect numeric values | Met | R03, R04, R09 | Same |
| 3 | Duplicate invoices | Met | R10, R11, R12 | Same; R10 and R11 recall 4 of 4 |
| 3 | Subtotal, tax, line items and total consistent | Met | R06, R07, R08, `Decimal` with tolerance 0.01 | Same; R06 and R07 recall 9 of 9 |
| 3 | Flag records for manual review | Met | Status `needs_review`; Review page | Review decision: 18 of 18 that needed review were flagged |
| 4 | REST API: upload, status, results, search, corrections, failed-job reprocessing | Met | [API](api-and-frontend.md#2-endpoints) | `backend/tests/api/` (128 tests), including 401, 404, 413, 415, 422 |
| 4 | Background processing for OCR and AI | Met | Celery workers with time limits and retries | `failure/test_pipeline.py` |
| 5 | Store metadata, text, results, validation errors, processing history | Met | [Database schema](database-schema.md) | Schema document checked against the models in every test run |
| 5 | Keyword filtering | Met | PostgreSQL full text, list filters | `api/test_search_api.py` |
| 5 | Semantic search | Met | pgvector, `all-MiniLM-L6-v2`, hybrid ranking | Same |
| 6 | Upload multiple documents | Met | Home page | [Screenshot](screenshots/upload.png) |
| 6 | Monitor processing progress | Met | Per-file progress and stages, refreshed every second | [Screenshot](screenshots/progress.png) |
| 6 | Inspect extracted information | Met | Document page with original and evidence | [Screenshot](screenshots/document.png) |
| 6 | Review validation errors | Met | Errors beside the fields; Review page | [Screenshots](screenshots/review.png) |
| 6 | Correct values | Met | Editable fields, re-validated on save | [Screenshot](screenshots/corrected.png); `api/test_corrections_api.py` |
| 6 | Search processed documents | Met | Search page | [Screenshot](screenshots/search.png) |
| 7 | Tests: processing, OCR, spreadsheets, AI extraction, validation, API, failures | Met | `backend/tests/` | [Test results](../results/test-results.md): 540 tests, coverage 94 to 99% on ingestion, extraction, validation |
| 7 | Labelled dataset evaluation with accuracy, time, success and failure rate | Met | `eval/` | [Evaluation report](../eval/evaluation-report.md) |

## Deliverables

| # | Deliverable | Where |
|---|---|---|
| 1 | Git repository with source code | This repository; no secrets, datasets, caches or build output are committed |
| 2 | README and setup instructions | [README.md](../README.md) |
| 3 | Architecture diagram and database schema | [architecture.md](architecture.md), [database-schema.md](database-schema.md) |
| 4 | Working backend API and frontend | [api-and-frontend.md](api-and-frontend.md), with diagrams and screenshots |
| 5 | PDF, image, Excel and CSV pipelines | [pipelines.md](pipelines.md) |
| 6 | Automated tests and test results | `backend/tests/`, `eval/tests/`, `frontend/src/lib/*.test.ts`; [results/](../results/README.md) (images and full output) |
| 7 | Evaluation report with measured metrics | [eval/evaluation-report.md](../eval/evaluation-report.md), raw data in `eval/results/` |
| 8 | Recorded walkthrough | [demo/demo_docintel.mp4](../demo/demo_docintel.mp4); script in [walkthrough.md](walkthrough.md) |
| 9 | AI prompts and disclosure | [PROMPT.md](PROMPT.md), `backend/app/extraction/prompts.py`, [ai-disclosure.md](ai-disclosure.md) |

## Quality goals

| Goal | What was done | Evidence |
|---|---|---|
| Performance and speed | Parallel OCR pages and model requests, short answer format, models loaded at start, cached answers | Eight sample files: 85.8 s before, 31.4 s after ([design decisions](design-decisions.md#speed)); median 2.11 s per document in the evaluation |
| Scalability | Stateless API, workers scale with `docker compose up --scale worker=N`, large files streamed and batched | [Architecture, scaling](architecture.md#10-scaling); 1000-page stress test |
| Reliability | Retries with backoff, time limits, late acknowledgement, resume from the last stage, no silent failures | `failure/test_pipeline.py` (43 tests) |
| Security | API key kept on the server, upload checks, rate limits, local-only ports, prompt-injection defences, no document text in logs | [security.md](security.md); `api/test_security_api.py` |

## Known gaps

- Accuracy was measured on synthetic documents only.
- OCR misreads can pass validation: 4 of 56 documents were marked done with a wrong or missing
  value.
- The 1000-page file was not extracted with the real model, which needs more quota than the
  free tier gives.
- No login on the web interface; it is published on the local machine only.
