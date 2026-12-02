# Security notes

Status of the [PLAN.md section 12](PLAN.md) checklist on 2026-11-28. "Test" means an automated
test in the repository; "check" means a command run against the local Docker stack.

| Item | How it is done | Verified by |
|---|---|---|
| Upload validation | Extension allowlist, magic bytes, per-file and per-request size limits, file count limit | Test: `api/test_upload.py`, `unit/test_filetype.py` |
| Stored files | Random names, outside any web root; the download path comes only from the database and must stay inside the upload folder | Test: `test_file_cannot_escape_the_upload_folder` |
| Authentication | `X-API-Key` on every route except `/api/health`, compared in constant time; an unset key rejects everything | Test: `test_every_endpoint_requires_the_api_key` |
| Rate limiting | slowapi, counted in Redis, with a stricter upload limit | Test: `api/test_security_api.py` |
| CORS | Allowlist from `ALLOWED_ORIGINS` | Test: `test_cors_allowlist` |
| SQL injection | SQLAlchemy expressions with bound parameters; the only literal SQL is fixed text in migrations and one search setting | Test: `test_hostile_queries_are_just_text`; code review |
| Decompression bombs | Limits on expanded spreadsheet size and ratio, image pixels, PDF and TIFF pages, spreadsheet rows | Test: ingestion tests |
| Time limits | Soft and hard limits and capped retries on the worker task | Test: `test_task_has_limits_and_retry_policy` |
| Logs | Document ids, stages and reason codes only; unexpected errors log the type and location, not the message | Test: log tests in `failure/test_pipeline.py`; check: no `.env` secret or invoice text in 175 log lines after an end-to-end run |
| Secrets | `.env` is git-ignored, `.env.example` is committed, settings hide secrets in their text form | Test: `unit/test_config.py`; check: `git check-ignore .env` |
| Containers | `api` and `worker` run as `app`, `web` as `node`; PostgreSQL and Redis use their own users | Check: `ps` in each container |
| Network | Only `web` and `api` are published, and only on `127.0.0.1` | Check: `docker compose ps` |
| Dependencies | Direct dependencies pinned; npm lockfile committed | Check: `npm audit --omit=dev` and `pip-audit` reported no known vulnerabilities |
| Prompt injection | Document text goes only in the user message inside delimiters it cannot close; output must fit the schema; every value must appear in the source; the model has no tools | Test: `unit/test_extraction.py` |
| Web interface | The API key stays on the server; requests are forwarded only for known paths, from the same origin, under an allowed host name; Content-Security-Policy and frame headers | Test: `frontend/src/lib/guard.test.ts`; check: foreign origin and host returned 403 |

## What is not covered

- **The web interface has no login.** Anyone who can reach port 3000 can read and change data.
  It is published on `127.0.0.1` only. A shared deployment needs user authentication in front.
- **No TLS.** A deployment needs a reverse proxy that terminates HTTPS.
- **Rate limits are per client address.** All web users share one address as seen by the API.
- **Upload size without `Content-Length`.** Each file is still limited while it is saved, but a
  chunked request is first buffered to a temporary file.
- **Data leaving the host.** Extracted invoice text is sent to Groq. File names are not.
- **Data at rest.** Uploads and the database are not encrypted, and validated model answers are
  cached in Redis for seven days. There is no delete endpoint or retention policy.
- **No malware scanning** of uploaded files.
- **Interactive API documentation** at `/docs` is open on the local port. It shows the routes,
  not data.
- **Transitive Python dependencies** are not locked.
