"""Measure how long documents take, from upload to final status, through the real API.

    python eval/latency.py --api http://localhost:8100/api --label before

Files are sent one at a time, with a pause between them so the model provider's rate limit
does not distort the timings. The first file also shows the cost of a cold worker. Use an
empty database and an empty cache (a fresh Compose project).
"""

import argparse
import json
import time
from datetime import datetime
from pathlib import Path

import httpx
from run_eval import DATASET, FINAL, RESULTS, api_key, checked

FILES = (
    "batch_01_pdf.pdf",  # several invoices, and the first document after start-up
    "clean_004_jpg_noisy.jpg",
    "clean_002_scanned_pdf.pdf",
    "clean_001_pdf.pdf",
    "clean_007_tiff.tiff",
    "batch_03_pdf.pdf",
    "clean_006_png_lowres.png",
    "clean_008_xlsx.xlsx",
)
STAGES = ("ingest", "extract", "validate", "index")


def summarise(detail: dict, wall_s: float) -> dict:
    """Per-stage seconds and the wait before processing started, from the history."""
    history = detail["history"]
    seconds = dict.fromkeys(STAGES, 0.0)
    for entry in history:
        if entry["stage"] in seconds and entry["duration_ms"] is not None:
            seconds[entry["stage"]] += entry["duration_ms"] / 1000
    stamp = datetime.fromisoformat
    queued = next(e for e in history if e["stage"] == "queue")
    started = next((e for e in history if e["status"] == "started"), queued)
    waited = (stamp(started["created_at"]) - stamp(queued["created_at"])).total_seconds()
    return {
        "file": detail["filename"],
        "status": detail["status"],
        "invoices": detail["invoice_count"],
        "total_s": round(wall_s, 2),
        "queue_s": round(waited, 2),
        **{f"{name}_s": round(value, 2) for name, value in seconds.items()},
    }


def measure(client: httpx.Client, path: Path) -> dict:
    started = time.perf_counter()
    response = client.post("/documents", files=[("files", (path.name, path.read_bytes()))])
    document_id = checked(response)["documents"][0]["id"]
    while True:
        detail = checked(client.get(f"/documents/{document_id}"))
        if detail["status"] in FINAL:
            return summarise(detail, time.perf_counter() - started)
        time.sleep(0.1)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--api", default="http://localhost:8000/api")
    parser.add_argument("--label", required=True, help="name for this run, e.g. before")
    parser.add_argument("--pause", type=float, default=30.0, help="seconds between files")
    arguments = parser.parse_args()
    rows = []
    headers = {"X-API-Key": api_key()}
    with httpx.Client(base_url=arguments.api, headers=headers, timeout=60) as client:
        if checked(client.get("/documents", params={"size": 1}))["total"]:
            raise SystemExit("Use an empty database, so results are comparable.")
        for number, name in enumerate(FILES):
            if number:
                time.sleep(arguments.pause)
            rows.append(measure(client, DATASET / name))
            print(json.dumps(rows[-1]), flush=True)
    RESULTS.mkdir(parents=True, exist_ok=True)
    path = RESULTS / f"latency_{arguments.label}.json"
    path.write_text(json.dumps(rows, indent=1), encoding="utf-8")
    print(f"total {sum(r['total_s'] for r in rows):.1f} s; written to {path}")


if __name__ == "__main__":
    main()
