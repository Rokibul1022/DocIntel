# AI-assisted development disclosure

> **Draft.** The sections marked **[to complete]** must be filled in by the author before
> submission.

## Tools used

| Tool | Used for |
|---|---|
| Claude (Anthropic) through Claude Code; models Claude Opus 5.5 and Claude Sonnet 5.5 | Planning, writing code and tests, running commands, debugging, evaluation and documentation |
| Groq-hosted `openai/gpt-oss-120b`, with `openai/gpt-oss-20b` as fallback | At run time: extracting invoice fields from document text, and mapping unclear spreadsheet headers |
| `all-MiniLM-L6-v2` (sentence-transformers) | At run time: embeddings for semantic search |

Tesseract is used for OCR.

## What the AI assistant produced

- The execution plan, built from the project documents and the assessment brief
- The application code: backend, background worker, database migrations and web interface
- Docker and tooling configuration
- The automated tests and test fixtures
- The synthetic dataset generator, evaluation and stress-test scripts, and their runs
- The architecture, schema, pipeline, API and interface diagrams, and the interface
  screenshots
- The README, design decisions, security notes, database schema, pipeline and interface
  documents, test results, evaluation report and the draft of its written analysis, the
  requirements checklist and the walkthrough script
- The speed changes and their before-and-after measurements

## What I decided

- To use `openai/gpt-oss-120b` with a smaller fallback model, after the planned model turned
  out to be unavailable
- That one file of about 1000 pages holds many invoices, so the system must split it
- The order of the work and which deliverables to build next

## What I wrote or changed myself

**[to complete]** List only what you did yourself, for example parts of the planning
documents, code you edited, or text you rewrote. If you changed nothing by hand, say so.

## How the output was verified

Done during development with the assistant:

- Automated backend and frontend tests, lint and build ([test results](../results/test-results.md))
- One test against the real model
- An evaluation on 80 labelled synthetic documents ([evaluation report](../eval/evaluation-report.md))
- End-to-end runs against the running system, including a scripted browser run

These checks found real defects that were then fixed, among them poor OCR on noisy images, a
log statement that could expose text, and an Excel layout read incorrectly.

Done by me: **[to complete]** for example manual testing, code review, or a fresh-clone run.
State only what you actually did.

## Prompts

- **Run-time prompts** are in [PROMPT.md](PROMPT.md), Part C, and implemented in
  `backend/app/extraction/prompts.py`. Two changes from the first version: the prompt names
  the file `document.<ext>` instead of sending the real file name, and the requested answer
  was shortened (line items without evidence, no page numbers), because generating it took
  most of the processing time.
- **Build prompts:** [PROMPT.md](PROMPT.md), Parts A and B, hold the prepared prompts. The
  instructions given to the assistant during the sessions were short plain-language requests:

| Request, summarised | Result |
|---|---|
| Read the project files and make an execution plan | `EXECUTION_PLAN.md` |
| Fix the document file names, add an architecture document with a diagram, create a virtual environment and start building | Day 1 |
| Use `gpt-oss-120b` with a smaller backup model, handle large files with many invoices, and build days 2 to 4 | Extraction, validation, API, search, web interface, dataset generator |
| Produce the database schema document, the test results and the evaluation report | Evaluation scripts and the three documents |
| Add colors, visuals and animations to the web interface | The current interface design |
| Make processing finish sooner | Parallel OCR and model requests, a shorter answer format, the embedding model loaded at start, faster polling; measured before and after |
| Confirm every requirement is met; arrange the deliverables with diagrams, test results and the evaluation report | Pipeline and interface documents, screenshots, requirements checklist, walkthrough script; the evaluation and tests run again |
| Show the test results as images; put the architecture diagram in the README; final check before submission | Result images in `results/`, README diagram, a fresh-copy build and endpoint test |

## Known limitations of the AI components

From the [evaluation report](../eval/evaluation-report.md), which used synthetic documents only:

- OCR misread some characters on image files without lowering its confidence, and four
  documents were marked done with a wrong or missing value.
- The evidence check confirms that a value appears in the extracted text; it cannot detect
  that the text itself was read wrongly.
- Accuracy on real invoices has not been measured, and neither has the fallback model.
- Throughput is limited by the model provider's quota.

**[to complete]** Confirm that `PROMPT.md` matches how you worked, and say who wrote the
planning documents (`PLAN.md`, `AGENT.md`, `PROMPT.md`, `CLAUDE.md`).

