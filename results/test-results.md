# Test results

Run on 2026-12-02 14:58 UTC. All output below is copied from the run; each section shows the command that produced it.

## Summary

| Check | Result | Reported |
|---|---|---|
| Backend tests with coverage | Passed | `538 passed, 2 skipped in 122.87s (0:02:02)` |
| Live model test (one real request) | Passed | `1 passed, 539 deselected in 2.48s` |
| Schema document matches the models | Passed | `1 passed in 0.64s` |
| Lint | Passed | `All checks passed!` |
| Format | Passed | `116 files already formatted` |
| Frontend tests | Passed | `pass 14, fail 0` |
| Frontend lint and type check | Passed | `ESLint and the type check reported nothing` |
| Frontend production build | Passed | `Compiled successfully in 1000ms` |

## Environment

- Python (container): Python 3.11.18
- Tesseract (container): tesseract 5.5.0
- Node (host): v26.13.1
- Docker: Docker version 29.8.2, build 7fc2dff

## Coverage by package

The target in the project rules is at least 80% for ingestion, extraction and validation.

| Package | Line coverage |
|---|---|
| `app/ingestion` | 94% |
| `app/extraction` | 97% |
| `app/validation` | 99% |
| `app/search` | 98% |
| `app/api` | 98% |
| `app/workers` | 96% |
| `app/core` | 100% |
| `app/db` | 99% |

## Tests per file

| File | Tests |
|---|---|
| `backend/tests/api/test_corrections_api.py` | 19 |
| `backend/tests/api/test_documents_api.py` | 53 |
| `backend/tests/api/test_search_api.py` | 27 |
| `backend/tests/api/test_security_api.py` | 7 |
| `backend/tests/api/test_upload.py` | 22 |
| `backend/tests/failure/test_cross_documents.py` | 6 |
| `backend/tests/failure/test_pipeline.py` | 43 |
| `backend/tests/unit/test_config.py` | 2 |
| `backend/tests/unit/test_extraction.py` | 35 |
| `backend/tests/unit/test_filetype.py` | 22 |
| `backend/tests/unit/test_ingestion_image.py` | 18 |
| `backend/tests/unit/test_ingestion_pdf.py` | 11 |
| `backend/tests/unit/test_ingestion_spreadsheet.py` | 32 |
| `backend/tests/unit/test_live.py` | 1 |
| `backend/tests/unit/test_llm_client.py` | 22 |
| `backend/tests/unit/test_ocr.py` | 12 |
| `backend/tests/unit/test_parallel.py` | 6 |
| `backend/tests/unit/test_schema.py` | 2 |
| `backend/tests/unit/test_search_units.py` | 4 |
| `backend/tests/unit/test_segment.py` | 17 |
| `backend/tests/unit/test_spreadsheet_extractor.py` | 19 |
| `backend/tests/unit/test_validation.py` | 59 |
| `backend/tests/unit/test_values.py` | 59 |
| `backend/tests/unit/test_warm_up.py` | 5 |
| `eval/tests/test_generate_dataset.py` | 9 |
| `eval/tests/test_latency.py` | 1 |
| `eval/tests/test_metrics.py` | 20 |
| `eval/tests/test_report.py` | 6 |
| `eval/tests/test_schema_doc.py` | 1 |
| **Total** | **540** |

## What is not covered

- Tests replace the language model with a fake, except the live test.
- OCR tests use generated pages, not real scans.
- The web interface has unit tests for its helpers and request checks only; there are no automated browser tests in the repository.
- No load test of many simultaneous users.

## Output

### Backend tests with coverage

`docker compose exec -T api pytest -q -rs --cov=app --cov-report=term-missing`

```text
........................................................................ [ 13%]
........................................................................ [ 26%]
........................................................................ [ 40%]
........................................................................ [ 53%]
.........s.............................................................. [ 66%]
........................................................................ [ 80%]
........................................................................ [ 93%]
...................................s                                     [100%]
================================ tests coverage ================================
_______________ coverage: platform linux, python 3.11.18-final-0 _______________

Name                                              Stmts   Miss  Cover   Missing
-------------------------------------------------------------------------------
backend/app/__init__.py                               0      0   100%
backend/app/api/__init__.py                           0      0   100%
backend/app/api/corrections.py                       40      0   100%
backend/app/api/documents.py                        104      0   100%
backend/app/api/errors.py                            33      0   100%
backend/app/api/health.py                            31      8    74%   21-22, 27-32
backend/app/api/jobs.py                              26      0   100%
backend/app/api/queries.py                          104      0   100%
backend/app/api/schemas.py                          188      0   100%
backend/app/api/search.py                            56      1    98%   42
backend/app/core/__init__.py                          0      0   100%
backend/app/core/config.py                           70      0   100%
backend/app/core/errors.py                           40      0   100%
backend/app/core/logging.py                          19      0   100%
backend/app/core/ratelimit.py                         7      0   100%
backend/app/core/security.py                         10      0   100%
backend/app/core/storage.py                          33      0   100%
backend/app/db/__init__.py                            0      0   100%
backend/app/db/models.py                            136      0   100%
backend/app/db/session.py                            14      2    86%   25-26
backend/app/extraction/__init__.py                    0      0   100%
backend/app/extraction/evidence.py                  109      7    94%   69, 81, 135, 158, 161-162, 169
backend/app/extraction/extract.py                   146      5    97%   122, 170-171, 176, 191
backend/app/extraction/llm.py                       170      5    97%   44, 87-88, 94-95
backend/app/extraction/merge.py                      29      0   100%
backend/app/extraction/persist.py                    56      4    93%   31, 41-42, 79
backend/app/extraction/prompts.py                    17      0   100%
backend/app/extraction/schema.py                     58      2    97%   23, 26
backend/app/extraction/segment.py                    32      0   100%
backend/app/extraction/spreadsheet_extractor.py     256     11    96%   145, 210-211, 242-245, 338, 364, 391-393
backend/app/extraction/types.py                      66      0   100%
backend/app/extraction/values.py                    126      2    98%   90-91
backend/app/ingestion/__init__.py                     0      0   100%
backend/app/ingestion/corrupt.py                     11      0   100%
backend/app/ingestion/filetype.py                    53      0   100%
backend/app/ingestion/image.py                       51      7    86%   30-33, 35-36, 51
backend/app/ingestion/image_preprocess.py            56      0   100%
backend/app/ingestion/ocr.py                         38      0   100%
backend/app/ingestion/parallel.py                    30      0   100%
backend/app/ingestion/pdf.py                         77     13    83%   29-31, 39, 48-50, 58, 79, 91-94
backend/app/ingestion/router.py                      17      0   100%
backend/app/ingestion/spreadsheet.py                216     16    93%   51, 79, 96, 178-188, 195, 197, 213, 230, 243-245, 255, 267, 271-272
backend/app/ingestion/types.py                       19      0   100%
backend/app/main.py                                  45      0   100%
backend/app/search/__init__.py                        0      0   100%
backend/app/search/embeddings.py                     60      3    95%   48-49, 85
backend/app/search/hybrid.py                         13      0   100%
backend/app/search/index.py                          19      0   100%
backend/app/search/keyword.py                        26      0   100%
backend/app/search/semantic.py                       18      0   100%
backend/app/search/types.py                          37      0   100%
backend/app/validation/__init__.py                    0      0   100%
backend/app/validation/corrections.py                57      0   100%
backend/app/validation/crossverify.py                31      0   100%
backend/app/validation/decide.py                     14      0   100%
backend/app/validation/duplicates.py                 46      0   100%
backend/app/validation/rules.py                     151      0   100%
backend/app/validation/service.py                    98      2    98%   94, 201
backend/app/workers/__init__.py                       0      0   100%
backend/app/workers/celery_app.py                    15      1    93%   32
backend/app/workers/history.py                       27      0   100%
backend/app/workers/pipeline.py                     122      2    98%   52, 213
backend/app/workers/queue.py                         44      1    98%   33
backend/app/workers/stages.py                       185      3    98%   122, 143, 301
backend/app/workers/tasks.py                         34      8    76%   24-27, 37-38, 59-60
-------------------------------------------------------------------------------
TOTAL                                              3586    103    97%
=========================== short test summary info ============================
SKIPPED [1] backend/tests/unit/test_live.py:26: Run with -m live to call the real API.
SKIPPED [1] eval/tests/test_schema_doc.py:15: docs/ is not part of the container image
538 passed, 2 skipped in 122.87s (0:02:02)
```

### Live model test (one real request)

`docker compose exec -T worker pytest -m live -q -s -p no:logging`

```text
{"ts": "2026-12-02T14:57:56.927408+00:00", "level": "INFO", "logger": "httpx", "message": "HTTP Request: POST https://api.groq.com/openai/v1/chat/completions \"HTTP/1.1 200 OK\""}
{"ts": "2026-12-02T14:57:56.927998+00:00", "level": "INFO", "logger": "app.extraction.llm", "message": "llm answer from openai/gpt-oss-120b using 1303 tokens"}
{'invoice_number': 'INV-2041', 'invoice_date': '2026-03-14', 'supplier_name': 'ACME SUPPLIES LTD', 'customer_name': 'Northwind Traders', 'subtotal': '181.00', 'tax': '18.10', 'total': '199.10', 'currency': 'USD'} openai/gpt-oss-120b
.
1 passed, 539 deselected in 2.48s
```

### Schema document matches the models

`pytest -q eval/tests/test_schema_doc.py`

```text
.                                                                        [100%]
1 passed in 0.64s
```

### Lint

`ruff check backend eval scripts`

```text
All checks passed!
```

### Format

`ruff format --check backend eval scripts`

```text
116 files already formatted
```

### Frontend tests

`cd frontend && npm test`

```text
> docintel-web@0.1.0 test
> node --test "src/**/*.test.ts"

✔ upload checks (1.8082ms)
✔ files are grouped per request (1.5851ms)
✔ snippets are split around matches without using HTML (0.8004ms)
✔ labels and values (0.8776ms)
✔ trailing zeros are trimmed without rounding (0.4276ms)
✔ same-origin requests to API paths pass (46.4516ms)
✔ other websites cannot post (0.7535ms)
✔ unknown host names are refused (DNS rebinding) (0.3669ms)
✔ only known paths and methods are forwarded (0.4452ms)
✔ status tones (2.5397ms)
✔ file kinds from a type or a file name (0.4822ms)
✔ stage position (0.1969ms)
✔ bar segments drop empty groups and add up to 100 (1.2232ms)
✔ confidence levels use the review threshold (0.2923ms)
ℹ tests 14
ℹ suites 0
ℹ pass 14
ℹ fail 0
ℹ cancelled 0
ℹ skipped 0
ℹ todo 0
ℹ duration_ms 321.3598
```

### Frontend lint and type check

`cd frontend && npm run lint`

```text
> docintel-web@0.1.0 lint
> eslint . && tsc --noEmit
```

### Frontend production build

`cd frontend && npm run build`

```text
> docintel-web@0.1.0 build
> next build

▲ Next.js 16.4.6 (Turbopack)
✓ Running next.config.ts took 54ms

  Creating an optimized production build ...
✓ Compiled successfully in 1000ms
  Running TypeScript ...
  Finished TypeScript in 2.4s ...
  Collecting page data using 10 workers ...
  Generating static pages using 10 workers (0/2) ...
✓ Generating static pages using 10 workers (2/2) in 1449ms
  Finalizing page optimization ...

Route (app)
┌ ƒ /
├ ƒ /_not-found
├ ƒ /api/backend/[...path]
├ ƒ /documents
├ ƒ /documents/[id]
├ ○ /icon.svg
├ ƒ /review
└ ƒ /search


ƒ Proxy (Middleware)

○  (Static)   prerendered as static content
ƒ  (Dynamic)  server-rendered on demand
```
