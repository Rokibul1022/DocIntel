## Failure analysis

*Written after the run of 2026-12-02, the second full run, made after the speed changes
(parallel OCR and model requests, a shorter answer format). Revise it if the evaluation is run
again.*

Of 704 labelled header fields, 700 were correct, 3 were wrong and 1 was left empty. No value
was invented: all 4 fields that should have been empty stayed empty.

| Kind | Cases | Files | What happened |
|---|---|---|---|
| Invoice number | 3 | `defect_02_wrong_subtotal.pdf`, `clean_025_jpg_rotated.jpg`, `clean_042_scanned_pdf.pdf` | OCR read the supplier prefix `OFI` as `OF1` or `OF I` |
| Supplier left empty | 1 | `near_duplicate_2_renumbered.pdf` (digital PDF) | The model answered "supplier not identified" although the name is the first line of the page |
| Line item | 5 | 4 OCR files | A single-digit quantity (7 three times, 5 once) was read as letters such as `iT` or `vA` and ended up in the description, leaving the quantity empty; once a correct quantity `2` was also copied into the description |

**OCR is still the main source of errors.** All wrong values and all line item errors came
from image or scanned pages. These are the same patterns as in the first run on 2026-11-29, so
reading four pages at a time did not change what OCR produces.

**One new kind of error: a model omission on a clean PDF.** `near_duplicate_2_original.pdf`
and `near_duplicate_2_renumbered.pdf` have the same header text, and the model found the supplier
in one but not the other. Model output can differ between runs even at temperature 0, and the
first run had no such case, so one run cannot show whether the shorter answer format made this
more likely. The system behaved as designed: the value was left empty, not guessed, and the
document went to review (R01). The cost was two missed near-duplicate warnings (R12), because
that rule compares supplier names.

**Some errors still pass unflagged.** Four documents were marked done although a value was
wrong or missing (`clean_002_scanned_pdf.pdf`, `clean_004_jpg_noisy.jpg`,
`clean_025_jpg_rotated.jpg`, `clean_042_scanned_pdf.pdf`):

- The evidence check confirms that a value appears in the extracted text. When OCR misreads a
  character, the wrong value does appear there, so it passes.
- OCR confidence on these pages is high (the mean in the OCR stress test was 94.8), far above
  the review threshold of 60, so rule R13 stays silent.
- No rule fires when a line has a unit price and an amount but no quantity. R08 only runs
  when all three are present.

**Diagnosis from the first run.** The affected pages were read again without the median noise
filter (`eval/results/ocr_diagnosis.txt`). Four of seven errors disappeared, which suggests the
filter damages thin strokes in some characters. It cannot simply be dropped, because it is what
makes noisy scans readable (see [design decisions](../docs/design-decisions.md)).

**Speed.** Processing took 2.08 s per document on average (median 2.11 s, slowest 6.58 s for a
scanned PDF), counting the time spent in the processing stages. The 1000-page
stress file was read, split into 769 invoices, validated and indexed in 104.6 s, with the model
replaced by a stand-in.

## Limitations

- **Synthetic data only.** One layout, one font, English labels, and defects that are cleanly
  injected. No real or public invoices were included, although PLAN.md calls for a few.
- **Not a held-out set.** The system was developed and debugged on samples from the same
  generator. Accuracy on unseen layouts is likely to be lower.
- **Labels the splitter expects.** Invoices announce their number as "Invoice Number:", which
  suits the invoice splitter.
- **Few empty fields.** Only four fields should have been empty, and none of them was a
  customer, tax or currency, so the evidence on invented values is weak.
- **Two runs, one main model.** The fallback model answered 1 of 62 model-extracted invoices,
  too few to measure its accuracy. Results vary between runs, as the supplier case shows.
- **One document at a time.** Files were uploaded one by one with pauses for the rate limit;
  behaviour under many simultaneous uploads was not measured.
- **Large files.** Extraction of the 1000-page file with the real model was not run. It needs
  far more model requests than the 1,000 per day that the provider allows one model on this key.

## What I would improve

1. Read image pages a second time with different cleanup, and flag every value on which the
   two readings disagree.
2. Add a warning for a line item that has a price and an amount but no quantity.
3. Apply the median filter only when a page is measurably noisy.
4. When a required header field comes back empty but the page has digital text, ask the model
   once more for that field only.
5. Evaluate on real invoices with varied layouts, with more cases of missing fields.
6. Run the large file through the real model on a plan with enough quota.
