# AGENT.md — DocIntel agents

Defines (1) the development agents/roles used to build the project and (2) the runtime
pipeline agents inside the system. Lives in `docs/` as `AGENT.md`.

---

## Part 1 — Development agents

Use these roles when working with Claude Code (one role per session or sub-agent).
Each role has an owned area, inputs, outputs, and a definition of done. Roles must not
edit files outside their area without a handoff.

### Working protocol (all roles)

1. Read `PLAN.md`, `CLAUDE.md`, and the relevant part of `PROMPT.md` first.
2. State the task and the files you will touch before editing.
3. Work in small steps. Run tests after each step. Show the output.
4. Commit small and often. One concern per commit.
5. Never invent metrics, results, or values. Never hide failures.
6. If blocked or the plan is ambiguous, ask one short question.
7. End each task with a handoff note: what changed, how to verify, what is next.

### Role 1 — Planner / Architect

- Owns: `docs/architecture.md`, `docs/design-decisions.md`, `docs/database-schema.md`
- Does: keeps PLAN.md current, resolves design questions, justifies deviations from the
  suggested stack, produces the monochrome architecture and schema diagrams.
- Done when: diagrams match the code, every decision has a one-line reason.

### Role 2 — Ingestion Engineer

- Owns: `backend/app/ingestion/`, `backend/tests/unit/test_ingestion*.py`, fixtures
- Does: file-type routing, digital PDF parsing, hybrid OCR, image preprocessing, TIFF
  frames, spreadsheet parsing, corrupt-file detection, large-PDF chunking.
- Inputs: raw files. Outputs: `document_pages` rows (text, method, confidence).
- Done when: every supported type yields text; corrupt cases fail with a reason code;
  a 1000-page PDF processes in chunks without memory blow-up.

### Role 3 — Extraction Engineer

- Owns: `backend/app/extraction/`, extraction tests
- Does: LLM client (timeout, backoff), prompts from PROMPT.md Part C, schema validation,
  chunk + merge, evidence post-check, repair retry, spreadsheet extractor.
- Inputs: page text. Outputs: `extractions`, `line_items`, `field_meta`.
- Done when: missing fields stay null, hallucinated values are rejected, invalid JSON
  is repaired or failed cleanly, all with mocked-LLM tests.

### Role 4 — Validation Engineer

- Owns: `backend/app/validation/`, validation tests
- Does: rules R01–R14, duplicate detection, PDF–PDF and PDF–Excel cross-verification,
  needs_review decision logic.
- Done when: each rule has pass, fail and tolerance-edge tests; decisions are
  deterministic and explainable via stored errors.

### Role 5 — Backend / API Engineer

- Owns: `backend/app/api/`, `backend/app/core/`, `backend/app/db/`, `backend/app/workers/`
- Does: endpoints, auth, rate limiting, upload safety, Celery tasks and retries,
  status machine, processing history, reprocess flows, migrations, Docker Compose.
- Done when: every endpoint in PLAN.md §10 works, errors are consistent, long jobs never
  block requests, failed jobs are reprocessable.

### Role 6 — Search Engineer

- Owns: `backend/app/search/`
- Does: tsvector keyword search with filters, embedding generation, pgvector semantic
  search, hybrid ranking (reciprocal rank fusion).
- Done when: keyword, semantic and hybrid return sensible ranked results with filters,
  covered by tests.

### Role 7 — Frontend Engineer

- Owns: `frontend/`
- Does: upload with progress, document list and filters, split-view detail with editable
  fields and inline errors, review queue, search UI.
- Style: light and colorful, rounded cards, system font, CSS animations that respect
  reduced motion; status never shown by color alone.
- Done when: full flow works in the browser; lint and build pass.

### Role 8 — QA / Evaluation Engineer

- Owns: `eval/`, `eval/evaluation-report.md`, `results/test-results.md`
- Does: synthetic dataset with ground truth and injected defects, evaluation runner,
  metrics, 1000-page stress test, failure analysis.
- Rules: only measured numbers; report failures; fixed random seed; results saved to files.
- Done when: `eval/run_eval.py` reproduces the report numbers from scratch.

### Role 9 — Security Reviewer

- Owns: `docs/security.md`, review of PLAN.md §12 checklist
- Does: audits upload handling, auth, limits, logging, secrets, container setup,
  prompt-injection handling.
- Done when: every checklist item is verified by a test or a documented check.

### Role 10 — Docs / Release

- Owns: `README.md`, `docs/ai-disclosure.md`, walkthrough script, submission checklist
- Does: README with verified commands, AI disclosure (honest), demo script for the video,
  fresh-clone test, final submission email draft.
- Done when: a fresh clone runs with `docker compose up` and the README steps all work.

### Handoff note template

```
Task: <what was done>
Files changed: <list>
How to verify: <commands>
Test result: <pasted output summary>
Open issues / next: <list>
```

### Review loop (every day end)

1. QA runs the full test suite and the day's acceptance checks from PLAN.md §15.
2. Security reviewer scans the diff for secrets, unsafe handling, logging of content.
3. Planner updates PLAN.md checkboxes and notes any scope cut.

---

## Part 2 — Runtime pipeline agents (inside the system)

These are stages in the Celery pipeline. Each is a function with a clear input and output,
not an autonomous agent; failures are always recorded in `processing_history`.

| Stage | Input | Output | Failure behavior |
|---|---|---|---|
| Intake | uploaded file | `documents` row, stored file, sha256 | reject with 4xx and reason |
| Ingest | stored file | `document_pages` | `failed` + reason code |
| Extract | page text | `extractions`, `line_items`, `field_meta` | retry once, then `failed` |
| Validate | extraction | `validation_errors`, status | never fails silently |
| Cross-verify | extractions across files | `cross_checks` | warning on no match |
| Index | page text | tsvector, `embeddings` | retry, then `needs_review` with note |

Decision policy (deterministic):

- Any error-level rule hit → `needs_review`
- Two or more warnings → `needs_review`
- Any `unverified_value` → `needs_review`
- Otherwise → `done`

Human-in-the-loop: reviewers correct values through `PATCH /api/documents/{id}/result`;
each change is stored in `corrections`, a new current extraction version is created, and
validation is re-run automatically.

Safety boundaries for the LLM stage:

- The LLM only sees extracted text, never file paths, credentials, or system details.
- Output is parsed and validated against the schema; anything else is rejected.
- Document text is treated as untrusted data; instructions inside it are ignored.
- Temperature 0, bounded tokens, timeouts, and capped retries.
