"""Run the labelled dataset through the real API and measure the results.

    python eval/run_eval.py                 # submit, wait, score, write eval/results/
    python eval/run_eval.py --resume        # continue after an interruption or quota limit
    python eval/run_eval.py --score-only    # recompute metrics from the saved results
    python eval/run_eval.py --stress        # 1000-page and OCR stress tests (no model calls)

Run it against an empty database: documents already uploaded would look like duplicates.
A separate Compose project gives one without touching your own data:

    COMPOSE_PROJECT_NAME=docintel-eval docker compose up -d --build
"""

import argparse
import csv
import json
import os
import platform
import re
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

import httpx
from metrics import compute

ROOT = Path(__file__).resolve().parents[1]
DATASET = ROOT / "eval" / "dataset"
RESULTS = ROOT / "eval" / "results"
FINAL = {"done", "needs_review", "failed"}
RESUMABLE = {"LLM_RATE_LIMITED", "LLM_TIMEOUT", "LLM_UNAVAILABLE", "LLM_AUTH_FAILED"}
PIPELINE_STAGES = {"ingest", "extract", "validate", "index"}


def api_key() -> str:
    if key := os.environ.get("API_KEY"):
        return key
    for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
        if line.startswith("API_KEY="):
            return line.split("=", 1)[1].strip()
    raise SystemExit("API_KEY is not set and .env has none.")


def save(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, indent=1), encoding="utf-8")
    temporary.replace(path)


def checked(response: httpx.Response) -> dict:
    response.raise_for_status()
    return response.json()


class Runner:
    def __init__(self, client: httpx.Client, arguments: argparse.Namespace) -> None:
        self.client = client
        self.arguments = arguments

    def upload(self, path: Path) -> httpx.Response:
        while True:
            response = self.client.post(
                "/documents", files=[("files", (path.name, path.read_bytes()))]
            )
            if response.status_code != 429:
                return response
            time.sleep(10)

    def wait(self, document_id: str) -> dict:
        deadline = time.monotonic() + self.arguments.timeout
        while True:
            detail = checked(self.client.get(f"/documents/{document_id}"))
            if detail["status"] in FINAL:
                return detail
            if time.monotonic() > deadline:
                raise SystemExit(f"{detail['filename']} did not finish; rerun with --resume.")
            time.sleep(0.5)

    def invoices(self, document_id: str) -> list[dict]:
        found: list[dict] = []
        page = 1
        while True:
            body = checked(
                self.client.get(
                    f"/documents/{document_id}/result", params={"page": page, "size": 100}
                )
            )
            for invoice in body["invoices"]:
                flags = [flag for f in invoice["fields"].values() for flag in f["flags"]]
                found.append(
                    {
                        "invoice_index": invoice["invoice_index"],
                        "model": invoice["model"],
                        "fields": {k: v["value"] for k, v in invoice["fields"].items()},
                        "line_items": invoice["line_items"],
                        "rules": sorted({e["rule"] for e in invoice["validation_errors"]}),
                        "unverified": flags.count("unverified_value"),
                    }
                )
            if page * body["size"] >= body["total"]:
                return found
            page += 1

    def process(self, path: Path, entry: dict | None, remember) -> dict:
        """Submit one file (or continue it) and wait until it is finished.

        `remember` saves the document id as soon as it exists, so an interrupted run never
        uploads the same file twice.
        """
        started = time.monotonic()
        resumed = bool(entry)
        if entry is None:
            response = self.upload(path)
            if response.status_code in (413, 415, 422):
                return {
                    "status": "rejected_at_upload",
                    "error_code": response.json()["error"]["code"],
                }
            entry = {"id": checked(response)["documents"][0]["id"], "status": "pending"}
            remember(entry)
        elif entry["status"] != "pending":
            checked(self.client.post(f"/documents/{entry['id']}/reprocess"))
        document_id = entry["id"]
        detail = self.wait(document_id)
        wall = time.monotonic() - started
        durations = [
            item["duration_ms"]
            for item in detail["history"]
            if item["stage"] in PIPELINE_STAGES and item["duration_ms"] is not None
        ]
        return {
            "id": document_id,
            "status": detail["status"],
            "error_code": detail["error_code"],
            "processing_s": round(sum(durations) / 1000, 3),
            "wall_s": round(wall, 3),
            "resumed": resumed,
        }


def model_usage(since: str) -> dict | None:
    """Requests, tokens and rate limits from the worker's log. None without Docker access."""
    try:
        completed = subprocess.run(
            ["docker", "compose", "logs", "worker", "--no-log-prefix"],
            cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace",
        )  # fmt: skip
    except OSError:
        return None
    if completed.returncode:
        return None
    start = datetime.fromisoformat(since)
    tokens: list[int] = []
    limited = 0
    for line in completed.stdout.splitlines():
        try:
            entry = json.loads(line)
            if datetime.fromisoformat(entry["ts"]) < start:
                continue
        except (ValueError, KeyError, TypeError):
            continue
        message = entry.get("message", "")
        if answer := re.match(r"llm answer from \S+ using (\d+) tokens", message):
            tokens.append(int(answer.group(1)))
        limited += message.startswith("rate limited")
    if not tokens:
        return None
    return {"requests": len(tokens), "total_tokens": sum(tokens), "rate_limit_hits": limited}


def collect(arguments: argparse.Namespace, labels: dict) -> dict:
    raw_path = arguments.out / "raw_results.json"
    raw = {"documents": {}}
    if arguments.resume and raw_path.is_file():
        raw = json.loads(raw_path.read_text(encoding="utf-8"))
    headers = {"X-API-Key": api_key()}
    with httpx.Client(base_url=arguments.api, headers=headers, timeout=60) as client:
        runner = Runner(client, arguments)
        existing = checked(client.get("/documents", params={"size": 1}))["total"]
        if existing and not raw["documents"]:
            raise SystemExit(
                f"The database already holds {existing} documents, which would distort "
                "duplicate detection. Use an empty one (see --help)."
            )
        raw.setdefault("started_at", datetime.now(UTC).isoformat(timespec="seconds"))
        total = len(labels["documents"])
        for number, label in enumerate(labels["documents"], start=1):
            name = label["file"]
            entry = raw["documents"].get(name)
            unfinished = entry and (
                entry["status"] == "pending" or entry.get("error_code") in RESUMABLE
            )
            if entry and not unfinished:
                continue

            def remember(value: dict, key: str = name) -> None:
                raw["documents"][key] = value
                save(raw_path, raw)

            entry = runner.process(arguments.dataset / name, entry, remember)
            remember(entry)
            calls = 0
            if entry.get("id"):
                calls = sum(i["model"] != "rules" for i in runner.invoices(entry["id"]))
            print(
                f"[{number:3}/{total}] {name:44} {entry['status']:18} "
                f"{entry.get('error_code') or ''} {entry.get('processing_s', '')}",
                flush=True,
            )
            # Stay under the model's tokens-per-minute limit, so timings reflect the system.
            time.sleep(arguments.pace * calls)
        # Read results at the end: later documents change the flags of earlier ones.
        for entry in raw["documents"].values():
            if entry.get("id"):
                detail = checked(client.get(f"/documents/{entry['id']}"))
                entry["status"] = detail["status"]
                entry["invoices"] = runner.invoices(entry["id"])
    raw["finished_at"] = datetime.now(UTC).isoformat(timespec="seconds")
    raw["model_usage"] = model_usage(raw["started_at"])
    raw["environment"] = {
        "client_platform": platform.platform(),
        "pace_seconds_per_model_invoice": arguments.pace,
        "documents_one_at_a_time": True,
    }
    save(raw_path, raw)
    return raw


def score(arguments: argparse.Namespace, labels: dict, raw: dict) -> None:
    missing = [d["file"] for d in labels["documents"] if d["file"] not in raw["documents"]]
    if missing:
        raise SystemExit(f"{len(missing)} documents have no result yet; run with --resume.")
    metrics, rows = compute(labels["documents"], raw["documents"])
    metrics = {
        "run": {
            "started_at": raw.get("started_at"),
            "finished_at": raw.get("finished_at"),
            "dataset_seed": labels["seed"],
            "dataset_documents": labels["count"],
            "environment": raw.get("environment"),
            "model_usage": raw.get("model_usage"),
        },
        **metrics,
    }
    save(arguments.out / "metrics.json", metrics)
    with (arguments.out / "per_document.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    overall = metrics["fields"]["overall"]
    print(
        f"\nsuccess rate {metrics['documents']['success_rate']}, "
        f"field accuracy {overall['accuracy']} ({overall['correct']}/{overall['total']}), "
        f"line item F1 {metrics['line_items']['all_four_values']['f1']}\n"
        f"written to {arguments.out}"
    )


def compose(*arguments: str) -> str:
    completed = subprocess.run(
        ["docker", "compose", *arguments],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if completed.returncode:
        raise SystemExit(f"docker compose {arguments[0]} failed:\n{completed.stderr[-2000:]}")
    return completed.stdout


def stress(arguments: argparse.Namespace) -> None:
    large = arguments.dataset / "large"
    pdfs = sorted(large.glob("large_*_pages.pdf"))
    if not pdfs:
        raise SystemExit("Build the large file first: python eval/generate_dataset.py --large-pdf")
    compose("cp", str(pdfs[-1]), "worker:/tmp/large.pdf")
    results = {}
    for mode, extra in (("pipeline", []), ("ocr", ["--ocr-pages", str(arguments.ocr_pages)])):
        print(f"running the {mode} stress test...", flush=True)
        output = compose(
            "exec", "-T", "-e", "PYTHONPATH=/srv/backend", "worker",
            "python", "eval/stress_test.py", mode, "/tmp/large.pdf", *extra,
        )  # fmt: skip
        results[mode] = json.loads(output.strip().splitlines()[-1])
        print(json.dumps(results[mode], indent=1))
    results["measured_at"] = datetime.now(UTC).isoformat(timespec="seconds")
    save(arguments.out / "stress.json", results)


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--api", default="http://localhost:8000/api")
    parser.add_argument("--dataset", type=Path, default=DATASET)
    parser.add_argument("--out", type=Path, default=RESULTS)
    parser.add_argument("--pace", type=float, default=20.0, help="pause per model invoice (s)")
    parser.add_argument("--timeout", type=float, default=900.0, help="limit per document (s)")
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--score-only", action="store_true")
    parser.add_argument("--stress", action="store_true")
    parser.add_argument("--ocr-pages", type=int, default=100)
    arguments = parser.parse_args()
    if arguments.stress:
        stress(arguments)
        return
    labels = json.loads((arguments.dataset / "labels.json").read_text(encoding="utf-8"))
    if arguments.score_only:
        raw = json.loads((arguments.out / "raw_results.json").read_text(encoding="utf-8"))
    else:
        raw = collect(arguments, labels)
    score(arguments, labels, raw)


if __name__ == "__main__":
    sys.exit(main())
