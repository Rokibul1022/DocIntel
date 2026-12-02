# DocIntel

AI-powered document intelligence for invoices. Upload PDF, JPG, PNG, TIFF, XLSX, XLS or CSV
files; DocIntel reads them (digital text, OCR or spreadsheet parsing), extracts invoice fields
with a language model, validates them, cross-checks documents against each other, and serves
the results through a REST API and a web interface with keyword and semantic search. One file
may hold many invoices, up to 2,000 pages.

Values that are not found in the document are left empty; every extracted value keeps the text
it came from.

![Document page: the original on the left, extracted fields with evidence and validation on the right](docs/screenshots/document.png)

## Architecture

![DocIntel system architecture](docs/diagrams/architecture.svg)

The web interface and REST API only store uploads and queue work; Celery workers do the OCR,
model extraction, validation and indexing, and PostgreSQL with pgvector holds the results.
Details in [docs/architecture.md](docs/architecture.md).

## What it does

| Brief | How |
|---|---|
| Task 1: document processing | Digital PDF text with PyMuPDF; OCR with OpenCV cleanup and Tesseract for scans and images; all sheets of XLSX, XLS and CSV; corrupt, password-protected and oversized files fail with a reason. [Pipelines](docs/pipelines.md) |
| Task 2: AI extraction | Groq `openai/gpt-oss-120b` (fallback `gpt-oss-20b`), JSON mode, temperature 0, schema-checked; a value that does not appear in the source becomes `null` and is flagged |
| Task 3: validation | 14 rules: missing fields, numbers, line items vs subtotal, subtotal + tax vs total, duplicates, PDF-to-PDF and PDF-to-Excel cross-verification; flagged documents go to review |
| Task 4: backend API | FastAPI; uploads, status, results, search, corrections, reprocessing; OCR and model work run in Celery workers. [API and frontend](docs/api-and-frontend.md) |
| Task 5: database and search | PostgreSQL 16 with pgvector; full-text keyword search and filters, semantic search on `all-MiniLM-L6-v2` vectors, and a hybrid of both. [Schema](docs/database-schema.md) |
| Task 6: frontend | Next.js: multi-file upload, live progress, side-by-side review, corrections, search. [Screens](docs/api-and-frontend.md#4-screens) |
| Task 7: testing and evaluation | Backend, frontend and evaluation tests ([results](results/test-results.md)); an 80-document labelled evaluation ([report](eval/evaluation-report.md)) |

## Quick start

Requirements: [Docker Desktop](https://docs.docker.com/get-docker/) (or Docker Engine with
Compose v2), about 8 GB of free disk space, and a free [Groq](https://console.groq.com/keys) API
key.

```bash
git clone <repository-url> docintel && cd docintel
cp .env.example .env
```

Edit `.env` and set three values:

| Variable | Value |
|---|---|
| `API_KEY` | Any long random string, e.g. the output of `python -c "import secrets; print(secrets.token_urlsafe(32))"` |
| `POSTGRES_PASSWORD` | Letters and digits only, e.g. `python -c "import secrets; print(secrets.token_hex(16))"` |
| `GROQ_API_KEY` | Your Groq key |

Then start everything:

```bash
docker compose up -d --build
docker compose ps            # wait until api, worker, web, postgres and redis are "healthy"
```

| Address | What it is |
|---|---|
| http://localhost:3000 | Web interface |
| http://localhost:8000/docs | Interactive API documentation (send the `X-API-Key` header) |

- The first build takes several minutes: it downloads PyTorch and the embedding model (the
  backend image is about 3.3 GB). Database migrations run automatically.
- To use other ports, set `API_PORT` and `WEB_PORT` before `docker compose up`, and add the new
  web address to `ALLOWED_HOSTS` in `.env`.
- On Windows, run Compose from a path with an upper-case drive letter (`C:\...`). A lower-case
  `c:\`, which some editors use, fails with an "additional privileges" error.
- Stop with `docker compose down`; add `-v` to delete the database and uploaded files too.

## Try it with sample documents

The generator makes synthetic invoices with known answers. It needs Python 3.11:

```bash
python -m venv .venv
.venv/Scripts/python -m pip install -r backend/requirements-dev.txt    # Linux/macOS: .venv/bin/python
.venv/Scripts/python eval/generate_dataset.py --n 80 --seed 42
```

This writes the files and their ground truth (`labels.json`) to `eval/dataset/`. Upload a few
on the home page:

| File | What to expect |
|---|---|
| `clean_001_pdf.pdf`, `clean_002_scanned_pdf.pdf`, `clean_004_jpg_noisy.jpg` | Extracted, status Done |
| `clean_008_xlsx.xlsx`, `batch_02_csv.csv` | Spreadsheets, read without the model when the columns are clear |
| `defect_01_wrong_total.pdf` | Needs review: the total does not add up; correct it on the document page |
| `batch_01_pdf.pdf` | Several invoices in one file |
| `cross_2_invoice.pdf` and `cross_2_ledger.csv` | Cross-verification mismatch on both |
| `duplicate_1_original.pdf` and `duplicate_1_copy.pdf` | Duplicate flags |
| `corrupt_protected.pdf`, `corrupt_truncated.pdf` | Failed with a reason, reprocessable |

An invoice used between about 1,700 and 5,000 model tokens in our measurements; spreadsheets
with clear columns use none. The free Groq tier allows about 8,000 tokens per minute, so upload a few files at a time.

`--large-pdf` builds a 1000-page file with several hundred invoices. Reading and splitting it
takes seconds, but extracting all of it needs far more tokens than a free quota allows; see
[design decisions](docs/design-decisions.md#many-invoices-in-one-file).

`bash scripts/demo.sh` calls every API endpoint against the running stack.

## API

Send `X-API-Key` with every request except the health check. Full details, with diagrams, are
in [docs/api-and-frontend.md](docs/api-and-frontend.md).

| Method and path | Purpose |
|---|---|
| `POST /api/documents` | Upload files (multipart field `files`) |
| `GET /api/documents` | List; filter by `status`, `supplier`, `invoice_number`, `from`, `to`, `needs_review` |
| `GET /api/documents/{id}` | Status, progress and processing history |
| `GET /api/documents/{id}/result` | Invoices, line items, validation errors, cross-checks |
| `GET /api/documents/{id}/text` | Extracted page text |
| `GET /api/documents/{id}/file` | Original file |
| `PATCH /api/documents/{id}/result?invoice_index=1` | Correct values and re-validate |
| `POST /api/documents/{id}/reprocess` | Process again |
| `POST /api/jobs/reprocess-failed` | Reprocess every failed document |
| `GET /api/batches/{id}` | Progress of one upload |
| `GET /api/search?q=&mode=keyword\|semantic\|hybrid` | Search, with `supplier`, `from`, `to` |
| `GET /api/health` | Service health |

```bash
curl -H "X-API-Key: $API_KEY" -F "files=@eval/dataset/clean_001_pdf.pdf" http://localhost:8000/api/documents
```

## Tests

```bash
docker compose exec api pytest -q --cov=app          # backend, in containers
docker compose exec worker pytest -m live -s         # one real model call
cd frontend && npm ci && npm test && npm run lint && npm run build
```

The model is replaced by a fake in every test except the one marked `live`. Without Docker,
`.venv/Scripts/python -m pytest -q -rs` runs the tests that need no database or OCR engine.
The latest run is in [results/](results/README.md), as images and as the full output:

![Test results: all checks passed](results/summary.png)

## Evaluation

Measured on 80 generated documents on 2026-12-02 ([full report](eval/evaluation-report.md)):

| Measure | Result |
|---|---|
| Document success rate | 93.7% (75 of 80); 100% of the 75 readable files |
| Failure rate | 6.2% (5 of 80): the files built to be broken, each failed or rejected with a reason |
| Header field accuracy | 99.4% (700 of 704) |
| Line item F1 | 99.0% |
| Invented values | 0 of 4 fields that should stay empty |
| Injected defects found (precision / recall) | 96.4% / 93.1% |
| Processing time per document (median / p95) | 2.11 s / 4.08 s |
| 1000-page PDF, whole pipeline with the model replaced | 104.6 s, 769 invoices |

Most errors came from OCR on image files, and 4 documents were marked done although a value
was wrong or missing. These are synthetic documents, so the figures do not predict accuracy on
real invoices.

To run it again (it needs an empty database, so use a separate Compose project; stop your own
stack first because both use the same ports):

```bash
docker compose stop
export COMPOSE_PROJECT_NAME=docintel-eval          # PowerShell: $env:COMPOSE_PROJECT_NAME="docintel-eval"
docker compose up -d --build
.venv/Scripts/python eval/run_eval.py              # about 25 minutes; uses model quota
.venv/Scripts/python eval/run_eval.py --stress     # 1000-page and OCR stress tests
.venv/Scripts/python eval/report.py                # writes eval/evaluation-report.md
docker compose down -v                             # removes only the evaluation project
```

## Repository layout

```
backend/app/      api/ core/ db/ ingestion/ extraction/ validation/ search/ workers/
backend/tests/    unit/ api/ failure/ (plus fixtures)
frontend/src/     Next.js pages, components and a server-side API proxy
eval/             dataset generator, evaluation, stress and timing scripts, report, results/
results/          automated test results
scripts/          demo.sh, test report, schema document generator
docs/             design documents (below)
```

## Documentation

| Deliverable | Document |
|---|---|
| Architecture diagram | [docs/architecture.md](docs/architecture.md) |
| Database schema | [docs/database-schema.md](docs/database-schema.md) |
| Backend API and frontend | [docs/api-and-frontend.md](docs/api-and-frontend.md) |
| PDF, image, Excel and CSV pipelines | [docs/pipelines.md](docs/pipelines.md) |
| Test results | [results/](results/README.md): images, and the full output in `test-results.md` |
| Evaluation report | [eval/evaluation-report.md](eval/evaluation-report.md) |
| Requirements checklist | [docs/requirements-checklist.md](docs/requirements-checklist.md) |
| Walkthrough video | [demo/demo_docintel.mp4](demo/demo_docintel.mp4) (script: [docs/walkthrough.md](docs/walkthrough.md)) |
| AI prompts | [docs/PROMPT.md](docs/PROMPT.md), run-time prompts in `backend/app/extraction/prompts.py` |
| AI-assisted development | [docs/ai-disclosure.md](docs/ai-disclosure.md) |
| Design decisions and speed measurements | [docs/design-decisions.md](docs/design-decisions.md) |
| Security | [docs/security.md](docs/security.md) |
| Plans | [PLAN](docs/PLAN.md), [execution plan](docs/EXECUTION_PLAN.md), [agent roles](docs/AGENT.md) |

## Known limitations

- The web interface has no login and is published on the local machine only.
- Throughput is limited by the model provider's quota.
- Invoices are split by invoice number and page markers; two invoices on one page are not
  separated.
- OCR is configured for English.
- TIFF files are shown as extracted text, because browsers cannot display them.
- OCR can misread characters without lowering its confidence, so a wrong value from an image
  can pass validation.
- Accuracy has been measured on synthetic documents only.
