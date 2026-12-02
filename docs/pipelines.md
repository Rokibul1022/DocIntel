# Processing pipelines

How each file type becomes validated, searchable invoice data. All of this runs in the Celery
`worker`; the API only checks and stores the upload, then queues one task per document.

Code: `backend/app/ingestion/` (reading), `backend/app/extraction/` (fields),
`backend/app/validation/` (rules), `backend/app/search/` (indexing),
`backend/app/workers/stages.py` (the stages and their order).

## 1. Shared path

Every file type goes through the same five stages. Only the first one, ingestion, differs by
type.

```mermaid
%%{init: {'theme': 'neutral'}}%%
flowchart LR
    U[Upload<br/>POST /api/documents] --> I{Intake checks<br/>type, size, magic bytes}
    I -- rejected --> E4[4xx with a reason]
    I -- accepted --> Q[(Redis queue)]
    Q --> G[1 Ingest<br/>text per page]
    G --> X[2 Extract<br/>invoice fields]
    X --> V[3 Validate<br/>R01 to R14]
    V --> N[4 Index<br/>keyword and vectors]
    N --> D{Decision}
    D --> OK[done]
    D --> RV[needs_review]
    G -. error .-> F[failed + reason code]
    X -. error .-> F
    V -. error .-> F
    N -. error .-> F
    F -. reprocess .-> Q
```

| Stage | Writes | Typical time (measured, `eval/results/latency_after.json`) |
|---|---|---|
| Ingest | `document_pages`: text, method (`pdf_text`, `ocr`, `sheet`), OCR confidence | 0.01 s digital PDF; 0.5 to 2.2 s for an image or scanned page |
| Extract | `extractions`, `line_items`, evidence for each field | 1.5 to 3.5 s per model request; 0.02 s for a clear spreadsheet |
| Validate | `validation_errors`, `cross_checks` | 0.01 to 0.07 s |
| Index | `embeddings` (vectors); full-text index is a generated column | 0.03 to 0.25 s |

Each stage records its start, end, duration and any error in `processing_history`, and a
reprocessed document continues from the last completed stage.

## 2. PDF pipeline

```mermaid
%%{init: {'theme': 'neutral'}}%%
flowchart TD
    P[PDF file] --> O{Opens with PyMuPDF?}
    O -- no --> C1[failed: CORRUPT_FILE]
    O -- yes --> K{Checks}
    K -- password --> C2[failed: PASSWORD_PROTECTED]
    K -- "0 pages, or cut off<br/>with no end marker" --> C1
    K -- "over 2000 pages" --> C3[failed: PAGE_LIMIT_EXCEEDED]
    K -- ok --> L[For each page, in order]
    L --> T{Digital text of<br/>30+ characters?}
    T -- yes --> DT[Keep digital text<br/>method pdf_text]
    T -- no --> R[Render at 300 dpi,<br/>grayscale]
    R --> J[OCR job: cleanup + Tesseract<br/>up to 4 pages at once]
    J --> B{OCR text longer than<br/>the digital text?}
    B -- yes --> OT[OCR text<br/>method ocr + confidence]
    B -- no --> DT
    DT --> S[(document_pages,<br/>saved in groups of 25)]
    OT --> S
```

- A PDF can mix digital and scanned pages; each page is decided on its own.
- Pages are rendered on one thread (the PDF library is not thread-safe) and recognised on up to
  4 threads (`OCR_PARALLEL_PAGES`). Results are kept in page order, and only a few pages are
  held in memory, so a 1000-page file is streamed.
- A repaired PDF that still has its end marker is processed with the warning `pdf_repaired`.

## 3. Image pipeline (JPG, PNG, TIFF)

```mermaid
%%{init: {'theme': 'neutral'}}%%
flowchart TD
    I[Image file] --> O{Decodes with Pillow?}
    O -- no --> C1[failed: CORRUPT_FILE]
    O -- "too many pixels" --> C2[failed: FILE_TOO_LARGE]
    O -- yes --> F[Each frame is a page<br/>TIFF can hold many]
    F --> P1[Rotate by EXIF, grayscale]
    P1 --> P2[Upscale low-resolution input<br/>to about 300 dpi]
    P2 --> P3[Median filter 3x3<br/>removes speckle noise]
    P3 --> P4[Flatten background<br/>removes shadows and tint]
    P4 --> P5[Deskew up to 10 degrees<br/>projection profile]
    P5 --> T1[Tesseract, page mode 6]
    T1 --> Q{Confidence of<br/>60 or more?}
    Q -- yes --> S[(document_pages<br/>method ocr + confidence)]
    Q -- no --> T2[Tesseract again, page mode 4<br/>keep the better result]
    T2 --> S
```

- The cleanup steps were chosen by measuring character error rate on ten damaged variants of
  one page; see [design decisions](design-decisions.md#ocr-preprocessing-measurement).
- Low OCR confidence is not a failure: the page is kept and the invoice gets warning R13.
- Up to 4 frames of a multi-page TIFF are recognised at once.

## 4. Excel pipeline (XLSX, XLS)

```mermaid
%%{init: {'theme': 'neutral'}}%%
flowchart TD
    X[XLSX or XLS file] --> Z{Safety checks}
    Z -- encrypted --> C1[failed: PASSWORD_PROTECTED]
    Z -- "not a valid workbook" --> C2[failed: CORRUPT_FILE]
    Z -- "expands over the limit<br/>(zip bomb)" --> C3[failed: FILE_TOO_LARGE]
    Z -- ok --> R[Read every sheet<br/>openpyxl for XLSX, xlrd for XLS<br/>cached values, not formulas]
    R --> H[Find the header row<br/>in the first 25 rows]
    H --> M[Rows above the header<br/>kept as preamble]
    M --> T[Render as text pages<br/>200 rows each, header repeated]
    T --> S[(document_pages<br/>method sheet)]
    S --> E{Columns match<br/>invoice fields?}
    E -- "yes, by synonym or<br/>similar spelling" --> RB[Rule-based mapping<br/>no model call]
    E -- ambiguous --> LM[Model maps the headers only]
    E -- "no table" --> TX[Read as text by the model<br/>like a PDF]
    RB --> G[Group rows by invoice number]
    LM --> G
```

- Dates and numbers keep their cell types; amounts become `Decimal`.
- Sheets over 100,000 rows are cut off with the warning `rows_truncated`, which sends the
  document to review.

## 5. CSV pipeline

```mermaid
%%{init: {'theme': 'neutral'}}%%
flowchart TD
    C[CSV file] --> E[Decode<br/>byte-order mark, UTF-8, then detection]
    E -- unknown encoding --> F1[failed: CORRUPT_FILE]
    E --> D[Pick the delimiter<br/>comma, semicolon, tab or pipe<br/>that splits rows most consistently]
    D --> H[Find the header row]
    H --> T[Render as text pages]
    T --> S[(document_pages<br/>method sheet)]
    S --> M[Same column mapping<br/>as Excel]
```

Scoring delimiters by consistency keeps decimal commas (`1.234,56`) intact in semicolon files.

## 6. Extraction (PDF and image text, and spreadsheets without a table)

```mermaid
%%{init: {'theme': 'neutral'}}%%
flowchart TD
    G[(document_pages)] --> SP[Split into invoices<br/>by invoice number and<br/>Page 1 of N markers]
    SP --> B[Batches of 10 invoices per task]
    B --> PAR[Up to 3 invoices sent at once]
    PAR --> SZ{Fits one request?<br/>3,500 characters}
    SZ -- yes --> ONE[One request]
    SZ -- no --> MP[Header, totals and<br/>line-item passes, merged]
    ONE --> LLM[Groq gpt-oss-120b<br/>JSON mode, temperature 0<br/>fallback gpt-oss-20b]
    MP --> LLM
    LLM --> SC{Valid JSON and schema?}
    SC -- no --> RP[One repair request]
    RP --> SC2{Valid now?}
    SC2 -- no --> F[LLM_INVALID_JSON:<br/>empty invoice for review,<br/>or failed if the only one]
    SC -- yes --> EV
    SC2 -- yes --> EV[Evidence check:<br/>each value must appear<br/>in the page text]
    EV -- not found --> NU[value set to null,<br/>flag unverified_value]
    EV -- found --> PG[Page and evidence<br/>taken from the source]
    NU --> ST[(extractions, line_items)]
    PG --> ST
```

- The document text is placed between delimiters and treated as data; the file name is
  replaced by `document.<ext>`. See [security](security.md).
- Validated answers are cached in Redis, so a retry or reprocess spends no quota.
- When the quota is used up, the document fails with `LLM_RATE_LIMITED`, keeping the invoices
  already extracted; reprocessing continues with the rest.

## 7. Validation and indexing

```mermaid
%%{init: {'theme': 'neutral'}}%%
flowchart LR
    E[(extractions)] --> R1[Field rules<br/>R01 to R05]
    E --> R2[Arithmetic<br/>R06 to R09<br/>Decimal, tolerance 0.01]
    E --> R3[Duplicates<br/>R10 to R12]
    E --> R4[Cross-document check<br/>R14, PDF vs PDF or Excel]
    E --> R5[Confidence<br/>R13]
    R1 --> V[(validation_errors)]
    R2 --> V
    R3 --> V
    R4 --> V
    R4 --> X[(cross_checks)]
    R5 --> V
    V --> D{Any error, 2+ warnings,<br/>or an unverified value?}
    D -- yes --> NR[needs_review]
    D -- no --> OK[done]
    P[(document_pages)] --> CH[800-character chunks] --> EM[all-MiniLM-L6-v2<br/>384 dimensions] --> EB[(embeddings)]
```

| Rule | Checks | Severity |
|---|---|---|
| R01 | Invoice number, date, supplier and total present | error |
| R02 | Customer, currency and tax present | warning |
| R03 | Numbers readable; no negatives unless a credit note | error |
| R04 | Date valid, from 2000 to 30 days from today | error |
| R05 | Currency is an ISO 4217 code | warning |
| R06 | Line amounts add up to the subtotal | error |
| R07 | Subtotal plus tax equals the total | error |
| R08 | Quantity × unit price equals the line amount | warning |
| R09 | Tax rate between 0 and 30% | warning |
| R10 | Same supplier and invoice number in another document | error |
| R11 | Same file (SHA-256) uploaded before | error |
| R12 | Same supplier, total and date with a different number | warning |
| R13 | Low OCR or model confidence | warning |
| R14 | Values differ from another document with the same invoice | error |

A correction in the interface stores a new version, re-runs these rules for that invoice and
the documents related to it, and moves the document to `done` when nothing is left to review.
