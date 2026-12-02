# Backend API and frontend

How the web interface, the REST API and the workers fit together, which page calls which
endpoint, and what each screen shows. The full request contract is served live at
http://localhost:8000/docs (OpenAPI).

## 1. Services

```mermaid
%%{init: {'theme': 'neutral'}}%%
flowchart LR
    B[Browser] -->|pages| WEB
    B -->|"upload, poll, correct,<br/>reprocess"| PX
    subgraph WEB_SVC [web: Next.js, port 3000]
        WEB[Server-rendered pages]
        PX["/api/backend/* proxy<br/>adds X-API-Key, checks host"]
    end
    WEB -->|"GET, X-API-Key"| API
    PX -->|X-API-Key| API
    subgraph API_SVC [api: FastAPI, port 8000]
        API[Routes<br/>auth, rate limit, upload checks]
    end
    API --> PG[(PostgreSQL 16<br/>+ pgvector)]
    API -->|enqueue| RD[(Redis)]
    API --> FS[(uploads volume)]
    RD --> WK[worker: Celery<br/>OCR, extraction,<br/>validation, embeddings]
    WK --> PG
    WK --> FS
    WK -->|invoice text| GQ[Groq API]
```

- The browser never holds the API key: server-rendered pages call the API directly, and
  everything the browser sends goes through the Next.js proxy, which adds the key.
- Both published ports bind to the local machine only (`127.0.0.1` and `[::1]`).
- Request handlers never run OCR or the model; they store the file and queue a task.

## 2. Endpoints

Every endpoint except `/api/health` needs the `X-API-Key` header. Errors always have the shape
`{"error": {"code", "message", "detail"}}`.

```mermaid
%%{init: {'theme': 'neutral'}}%%
flowchart LR
    subgraph Documents
        U[POST /api/documents<br/>upload, 202]
        L[GET /api/documents<br/>list and filters]
        D["GET /api/documents/{id}<br/>status, progress, history"]
        R["GET /api/documents/{id}/result<br/>invoices, errors, cross-checks"]
        T["GET /api/documents/{id}/text<br/>page text"]
        F["GET /api/documents/{id}/file<br/>original file"]
        P["POST /api/documents/{id}/reprocess"]
    end
    subgraph Review
        C["PATCH /api/documents/{id}/result<br/>correct and re-validate"]
    end
    subgraph Jobs
        J[POST /api/jobs/reprocess-failed]
        BT["GET /api/batches/{id}<br/>upload progress"]
    end
    subgraph Search
        S["GET /api/search<br/>keyword, semantic, hybrid"]
    end
    H[GET /api/health]
```

| Method and path | Purpose | Main responses |
|---|---|---|
| `POST /api/documents` | Upload up to 20 files (multipart field `files`), 50 MB each | 202, 401, 413, 415, 422, 429 |
| `GET /api/documents` | List; filter by `status`, `supplier`, `invoice_number`, `from`, `to`, `needs_review` | 200, 422 |
| `GET /api/documents/{id}` | Status, progress, processing history | 200, 404 |
| `GET /api/documents/{id}/result` | Invoices with evidence, line items, validation errors, cross-checks | 200, 404 |
| `GET /api/documents/{id}/text` | Extracted text, page by page | 200, 404 |
| `GET /api/documents/{id}/file` | The original file | 200, 404 |
| `PATCH /api/documents/{id}/result?invoice_index=1` | Correct values; stores a new version and re-validates | 200, 404, 409, 422 |
| `POST /api/documents/{id}/reprocess` | Process again from the last completed stage | 202, 404, 409 |
| `POST /api/jobs/reprocess-failed` | Requeue every failed document | 202 |
| `GET /api/batches/{id}` | Progress of every document in one upload | 200, 404 |
| `GET /api/search?q=&mode=` | Search with `supplier`, `from`, `to` filters | 200, 422, 503 (semantic only) |
| `GET /api/health` | Database and Redis status | 200, 503 |

`bash scripts/demo.sh` calls each of them against the running stack. API tests cover every
endpoint, including 401, 404, 413, 415 and 422 ([test results](../results/test-results.md)).

## 3. Pages and the endpoints they use

```mermaid
%%{init: {'theme': 'neutral'}}%%
flowchart TD
    HOME["/ Upload<br/>drop many files"] -->|POST documents| UP[Batch progress<br/>polls every second]
    UP -->|"GET batches/{id}"| UP
    UP -->|open a file| DOC
    LIST["/documents<br/>list and filters"] -->|GET documents| LIST
    LIST --> DOC["/documents/{id}<br/>source left, fields right"]
    REV["/review<br/>needs review and failed"] -->|"GET documents?status="| REV
    REV --> DOC
    REV -->|POST jobs/reprocess-failed| REV
    SRCH["/search<br/>keyword, semantic, hybrid"] -->|GET search| SRCH
    SRCH -->|opens at the matching page| DOC
    DOC -->|"GET documents/{id}, result, text"| DOC
    DOC -->|"PATCH result: correct values"| DOC
    DOC -->|"POST reprocess"| DOC
```

## 4. Screens

Each Task 6 requirement and where it is in the interface. The screenshots were taken from the
running application after uploading 18 files from the generated dataset in one batch.

| Requirement | Where | Screenshot |
|---|---|---|
| Upload multiple documents | Home page: drag and drop or pick up to 20 files | [upload](screenshots/upload.png) |
| Monitor processing progress | Home page after upload: one progress bar and stage per file, updated every second; the document page shows each stage with its duration | [progress](screenshots/progress.png) |
| Inspect extracted information | Document page: the original file on the left, each field with its confidence and the source text it came from on the right, line items below | [document](screenshots/document.png) |
| Review validation errors | Document page: errors and warnings next to the field they concern; Review page lists every document that needs review or failed | [review](screenshots/review.png) |
| Correct values | Document page: edit a field and save; the invoice is re-validated at once and the change is kept as a new version | [corrected](screenshots/corrected.png) |
| Search processed documents | Search page: keyword, semantic or hybrid, with supplier and date filters; a result opens the document at the matching page | [search](screenshots/search.png) |
| Document list | Documents page: status counts, file type and filters | [documents](screenshots/documents.png) |
| Cross-verification | Document page: the differing values against the other document with the same invoice number | [cross-check](screenshots/cross-check.png) |

### Upload

![Upload page](screenshots/upload.png)

### Processing progress

![Batch progress](screenshots/progress.png)

### Documents

![Document list](screenshots/documents.png)

### Inspect one document and its validation errors

`defect_06_wrong_subtotal.png`: the subtotal printed on the invoice does not match its line
items, so R06 and R07 are raised next to the fields.

![Document page](screenshots/document.png)

### After a correction

The subtotal corrected to the sum of the line items: both errors clear, the invoice becomes
version 2 and the document moves to Done.

![Corrected document](screenshots/corrected.png)

### Cross-verification

`cross_2_invoice.pdf` against `cross_2_ledger.csv`, which records a different amount for one
line (R14 on both documents). Shown with the extracted text, the second view of the source.

![Cross-check](screenshots/cross-check.png)

### Review queue

![Review queue](screenshots/review.png)

### Search

![Search results](screenshots/search.png)

Status is never shown by color alone: every badge has an icon and a word. Animations are CSS
only and stop when the system asks for reduced motion.
