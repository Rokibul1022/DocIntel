# Design decisions

## Stack

| Decision | Reason |
|---|---|
| Python end to end, instead of NestJS | OCR, spreadsheet and ML libraries are Python; one language for API and workers |
| PostgreSQL with pgvector, instead of a separate vector database | One store to run, back up and join against document filters |
| Celery with Redis, instead of BullMQ | Native to Python, with retries and time limits built in |
| Local OCR and embeddings | No per-page cost, and page images and vectors stay on the host |

## Many invoices in one file

The brief mentions PDFs of about 1000 pages holding many invoices. PLAN.md assumed one invoice
per document, so this was added:

- A new invoice starts when a page shows a different invoice number, or "Page 1 of N" after a
  numbered invoice. No model calls are used for splitting.
- Each invoice is an `extractions` row with an `invoice_index` and a page range. Validation,
  corrections, search results and the review screen work per invoice.
- If a boundary is missed, the model is asked to report multiple invoices, which sends the
  record to review. Two invoices on one page cannot be separated.

## Language model

| Decision | Reason |
|---|---|
| `openai/gpt-oss-120b`, with `openai/gpt-oss-20b` as fallback | The planned `llama-3.3-70b-versatile` returned `model_not_found` on 2026-11-28 |
| Wait out limits of up to 5 s; use the fallback for longer ones; fail if both need more than 90 s | Keeps work moving without holding a worker for hours |
| 3,500 characters of document text per request; output budget of 1,000 + 1.2 per character, at most 5,000 tokens | The key allows 8,000 tokens per minute per model |
| Direct HTTP calls, not the Groq SDK | Full control of retry headers, and easy to test |
| The prompt says `document.<ext>` instead of the file name | File names are user input and may hold personal data |
| Validated answers are cached in Redis | Retries and reprocessing do not spend quota again |

Measured on 2026-11-28 with three invoices from the generated 1000-page file:

| Invoice | Tokens | Time |
|---|---|---|
| 1 page, 2 lines | 1,712 | 1.8 s |
| 1 page, 17 lines | 2,954 | 4.0 s |
| 2 pages, 39 lines | 5,046 | 7.6 s |

That file holds 769 invoices. At roughly 3,000 tokens each, extracting all of it takes millions
of tokens, so on this key it would run for hours at best and is likely to stop at a daily
quota. Reading and splitting it needs no model: 1000 pages were read in 5.69 s (176 pages per
second), all 769 invoices were separated correctly, and peak memory of the measuring process
was 151 MB.

## Validation choices

| Rule | Choice |
|---|---|
| R03 | Negative amounts are allowed when the text says "credit note" or "credit memo" |
| R04 | Valid dates run from 2000-01-01 to 30 days from today |
| R06 | Tolerance is the larger of 0.01 per line and 0.5% of the subtotal |
| R10 | Duplicates are compared PDF/image with PDF/image, and spreadsheet with spreadsheet. A spreadsheet repeating a PDF invoice is verification, not duplication |
| R14 | Any other document with the same invoice number (and supplier, when both name one) is compared on totals, date, currency and line amounts; both sides are flagged |
| R14 | A missing counterpart is recorded in `cross_checks` but is not a warning, which would otherwise apply to most uploads |
| Corrections | A correction creates a new version, confirms the submitted values and re-validates related documents |

## Deviations from and additions to PLAN.md

| Area | Decision | Reason |
|---|---|---|
| Schema | Added `documents.error_code`, `extractions.invoice_index`, page ranges, `embeddings.page_no` and extraction references on `cross_checks` | Reason codes, many invoices per file, page-level results |
| Schema | Added `NOT NULL` constraints, a status `CHECK` and indexes; one current extraction per invoice | Invalid rows are rejected by the database |
| Schema | `document_pages.tsv` is a generated column using the `simple` configuration | No trigger; no language-specific stemming of numbers and names |
| Image preprocessing | Background flattening replaces adaptive thresholding | Measured, see below |
| Upload | One file with a wrong type or size rejects the whole request (415 or 413) | A clear, atomic result |
| Upload | Empty files are accepted and then fail as `EMPTY_FILE` | The failure is recorded and visible |
| Duplicates | Identical files are stored again and flagged by R11 | The reviewer can see the duplicate |
| Reason codes | Added codes for every failure path (see `app/core/errors.py`) | Each failure is distinguishable |
| Damaged PDFs | A repaired PDF with no end-of-file marker is `CORRUPT_FILE`; others are processed with a warning | A cut-off file may silently lack pages |
| Spreadsheets | Columns are matched by synonym and `difflib`; the model is asked only when columns are ambiguous; free-form sheets are read as text | No quota spent on clear tables |
| Spreadsheets | A header row must have at least 75% as many labels as the best candidate | A details block above a table is not taken as its header |
| CSV | Delimiters are scored on how consistently they split rows | Keeps decimal commas intact |
| Chunks | Embedding chunks are 800 characters | The embedding model reads at most 256 tokens |
| Authentication | Static API key; `/api/health` is open | Simplest option PLAN.md allows |
| Tooling | One `pyproject.toml` at the root; a one-shot `migrate` service | Same settings everywhere; no manual migration step |
| Interface design | A colorful design with animations replaces the monochrome one (2026-12-01) | Requested by the author |
| Interface colors | Status colors always come with an icon and a name; file-type colors were checked for colorblind separation and are labelled | Color is never the only signal |
| Animations | CSS only, no animation library; switched off when the system asks for reduced motion | No new dependency; accessibility |
| Answer format | Line items are plain values without evidence; `page` and `note` are left out of the answer | Output tokens are most of the model time; the system finds pages and line evidence in the source text itself (see Speed) |
| Parallel work | Up to 3 invoices of one file are sent to the model at once; up to 4 pages are read by OCR at once | Measured, see Speed |
| Polling | The upload and document pages refresh every second instead of every 2 s | Results appear sooner |
| Ports | Published on both `127.0.0.1` and `[::1]` | On Windows, `localhost` tries IPv6 first; with IPv4 only, each new connection waited about 2 s |

## OCR preprocessing measurement

Character error rate on ten synthetic variants of one invoice page (Tesseract inside the
backend container, 2026-11-28). Lower is better.

| Variant | Mean | Noise (σ=22) | Noise (σ=40) | Salt and pepper | Shadow |
|---|---|---|---|---|---|
| Median + adaptive threshold (first version) | 0.166 | 0.406 | 0.898 | 0.011 | 0.011 |
| Grayscale only | 0.122 | 0.011 | 0.027 | 0.118 | 1.000 |
| Median only | 0.110 | 0.011 | 0.011 | 0.011 | 1.000 |
| Non-local means + adaptive threshold | 0.058 | 0.011 | 0.032 | 0.160 | 0.011 |
| **Median + background flattening (used)** | **0.011** | **0.011** | **0.011** | **0.011** | **0.011** |

The other variants were clean, blurred, low-resolution, rotated −5°, faint, and noisy plus
rotated. These are generated pages with one font and layout, so they compare methods and do
not predict accuracy on real scans.

## Speed

Measured on 2026-12-01 and 2026-12-02 in Docker on the development machine (12 CPU threads).

| Change | Measurement |
|---|---|
| Shorter answer format | Same invoices with `gpt-oss-120b`: 21.2 s and 7,739 output tokens before, 14.0 s and 4,504 after, with the same values extracted |
| Invoices of one file in parallel (3 at once) | A new request starts only after an earlier one succeeds, so nothing more is sent after a quota error |
| OCR pages in parallel (4 at once) | 12 scanned pages: 22.4 s one after another, 9 to 10 s four at a time. Tesseract is 1.2 to 3.2 s per page; image cleanup about 0.15 s |
| Embedding model loaded at start | The first document no longer waits for it: indexing took 6.87 s for the first file before, 0.25 s after |
| `localhost` on IPv6 too | A new connection to `localhost` took 2.45 to 2.75 s, to `127.0.0.1` about 0.45 s |
| Kept 300 dpi for scanned PDFs | 7 scanned PDFs: 300 dpi read 98 of 103 values in 18.1 s; 250 dpi 97 in 16.2 s; 200 dpi 96 in 13.0 s |

`eval/latency.py` uploads the same eight files, one at a time with 30 s between them, to a fresh
stack and records the seconds from upload until the final status
(`eval/results/latency_before.json`, `latency_after.json`):

| File | Invoices | Before | After |
|---|---|---|---|
| batch_01_pdf.pdf (first after start-up) | 4 | 21.00 | 4.07 |
| clean_004_jpg_noisy.jpg | 1 | 6.10 | 2.89 |
| clean_002_scanned_pdf.pdf | 1 | 19.21 | 4.87 |
| clean_001_pdf.pdf | 1 | 4.73 | 3.71 |
| clean_007_tiff.tiff | 1 | 6.63 | 3.76 |
| batch_03_pdf.pdf | 6 | 17.93 | 8.86 |
| clean_006_png_lowres.png | 1 | 7.89 | 2.99 |
| clean_008_xlsx.xlsx | 1 | 2.29 | 0.29 |
| **Total** | | **85.78** | **31.44** |

Most of the remaining time is the model provider's response time, which varies from request to
request (the same one-page PDF took 1.52 s in one run and 3.48 s in the next). The "before" run
used `localhost` from Windows, which adds about 2 s to the upload request.

## Known limitation

**PyMuPDF licence.** PyMuPDF is AGPL or commercial. That suits an assessment; a commercial
deployment would need a licence or a different PDF library.
