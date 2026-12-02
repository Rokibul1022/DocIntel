# Walkthrough script

A plan for the recorded walkthrough (deliverable 8), about 8 to 10 minutes. Each step names the
files to use from `eval/dataset/` (made by `python eval/generate_dataset.py --n 80 --seed 42`)
and what should be visible on screen.

Before recording:

1. `docker compose up -d --build` with an empty database (or a separate
   `COMPOSE_PROJECT_NAME`), and wait until `docker compose ps` shows every service healthy.
2. Open http://localhost:3000 and http://localhost:8000/docs in two browser tabs.
3. Have `eval/dataset/` open in a file manager for drag and drop.

| # | Time | Show | Say |
|---|---|---|---|
| 1 | 0:00 | README and [architecture diagram](architecture.md) | The problem, the services, why work runs in a queue |
| 2 | 0:45 | Home page: drop `clean_001_pdf.pdf`, `clean_002_scanned_pdf.pdf`, `clean_004_jpg_noisy.jpg`, `clean_007_tiff.tiff`, `clean_008_xlsx.xlsx`, `batch_02_csv.csv` at once | Multiple files and every format in one upload |
| 3 | 1:15 | The progress bars and stage names moving, every second | Monitoring progress; each file is independent |
| 4 | 2:00 | Open the scanned PDF: original on the left, fields with confidence and evidence on the right | Inspecting results; each value shows the text it came from |
| 5 | 2:45 | The processing history on the same page, with milliseconds per stage | Ingest, extract, validate, index |
| 6 | 3:15 | Upload `defect_01_wrong_total.pdf`, open it: status Needs review, the R07 error next to the total | Validation rules and review flags |
| 7 | 4:00 | Correct the total, save: the error clears and the status changes to Done | Corrections are new versions and re-validate at once |
| 8 | 4:45 | Upload `duplicate_1_original.pdf` and `duplicate_1_copy.pdf`: duplicate errors on both | Duplicate detection |
| 9 | 5:15 | Upload `cross_2_invoice.pdf` and `cross_2_ledger.csv`: the cross-check table showing the differing field | PDF to Excel/CSV cross-verification |
| 10 | 5:45 | Upload `batch_01_pdf.pdf`: one file, several invoices, each with its own page range | Many invoices in one file; the 1000-page case |
| 11 | 6:15 | Upload `corrupt_protected.pdf` and `corrupt_truncated.pdf`: Failed with a reason; Review page, Reprocess all failed | No silent failures; failed jobs can be reprocessed |
| 12 | 7:00 | Search page: keyword search for an invoice number, then semantic search such as "office furniture", supplier filter | Keyword and semantic search |
| 13 | 7:45 | http://localhost:8000/docs: try `GET /api/documents` with the API key | The REST API behind the interface |
| 14 | 8:15 | [Evaluation report](../eval/evaluation-report.md) and [test results](../results/test-results.md) | Measured accuracy, timing, success and failure rate; test counts and coverage |
| 15 | 9:00 | [AI disclosure](ai-disclosure.md) | How AI tools were used and checked |

Notes:

- Each invoice uses model quota; the files above need roughly 20 requests in total.
- Do not show `.env` or the API key on screen. In the API docs, paste the key off camera.
