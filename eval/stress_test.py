"""Stress tests run inside the worker container. Started by `run_eval.py --stress`.

pipeline  The large digital PDF through ingestion, splitting, validation and indexing. The
          language model is replaced by a pattern reader, so no quota is used and the
          numbers describe this system only.
ocr       The first pages of that file turned into scans and read with OCR.

Prints one JSON object as the last line of output.
"""

import argparse
import hashlib
import io
import json
import os
import re
import resource
import shutil
import time
import uuid
from pathlib import Path

import pymupdf
from sqlalchemy import func, select

from app.core.config import get_settings
from app.db.models import Document, DocumentStatus, Embedding, Extraction, ProcessingHistory
from app.db.session import get_sessionmaker
from app.extraction.extract import InvoiceExtractor
from app.extraction.llm import Completion
from app.ingestion.router import ingest
from app.search.embeddings import get_embedder
from app.workers import pipeline
from app.workers.history import add_history
from app.workers.stages import Services

DOCUMENT_TEXT = re.compile(r"<document_text>\n(.*?)\n</document_text>", re.DOTALL)
ROW = re.compile(r"^\s*(.*?\S)\s{2,}(\d+)\s+([\d,]+\.\d{2})\s+([\d,]+\.\d{2})\s*$", re.MULTILINE)
PATTERNS = {
    "invoice_number": r"Invoice Number:\s*(\S+)",
    "invoice_date": r"Invoice Date:\s*(\S+)",
    "supplier_name": r"^\s*(\S.*?(?:Ltd|Inc|GmbH))\b",
    "customer_name": r"Bill To:\s*(.+?)\s*$",
    "subtotal": r"Subtotal:\s*([\d,]+\.\d{2})",
    "tax": r"Tax:\s*([\d,]+\.\d{2})",
    "total": r"^\s*Total:\s*([\d,]+\.\d{2})",
    "currency": r"\b(USD|EUR|GBP|BDT)\b",
}
SCAN_DPI = 200


class PatternClient:
    """Answers extraction prompts by pattern matching, in place of the language model."""

    requests = 0

    def cache_key(self, system: str, user: str) -> str:
        return hashlib.sha256(user.encode()).hexdigest()

    def remember(self, completion: Completion) -> None:
        return None

    def complete(self, system: str, user: str, max_tokens: int) -> Completion:
        self.requests += 1
        text = DOCUMENT_TEXT.search(user).group(1)
        answer: dict = {}
        for name, pattern in PATTERNS.items():
            found = re.search(pattern, text, re.MULTILINE)
            value = found.group(1) if found else None
            if value and name in ("subtotal", "tax", "total"):
                value = value.replace(",", "")
            answer[name] = {"value": value, "confidence": 0.9, "evidence": None}
        answer["line_items"] = [
            {
                "description": {"value": description},
                "quantity": {"value": quantity},
                "unit_price": {"value": price.replace(",", "")},
                "amount": {"value": amount.replace(",", "")},
                "confidence": 0.9,
            }
            for description, quantity, price, amount in ROW.findall(text)
        ]
        return Completion(json.dumps(answer), "pattern-reader", self.cache_key(system, user))


def peak_mb() -> int:
    """Peak resident memory of this process. OCR subprocesses are not included: Linux reports
    a child's peak as at least its parent's, so it cannot be measured this way."""
    return round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024)


def run_pipeline_test(source: Path) -> dict:
    settings, sessions = get_settings(), get_sessionmaker()
    with sessions() as session:
        if session.scalar(select(func.count()).select_from(Document)):
            raise SystemExit("Run the stress test against an empty database.")
    document_id = uuid.uuid4()
    stored = f"{document_id.hex}.pdf"
    shutil.copy(source, Path(settings.upload_dir) / stored)
    with sessions.begin() as session:
        session.add(
            Document(
                id=document_id,
                filename="stress_large.pdf",
                stored_path=stored,
                file_type="pdf",
                mime="application/pdf",
                size_bytes=source.stat().st_size,
                sha256=hashlib.sha256(source.read_bytes()).hexdigest(),
                # Nothing is put on the queue, so only this process works on the row.
                status=DocumentStatus.QUEUED,
            )
        )
        session.flush()
        add_history(session, document_id, "queue", "queued")
    client = PatternClient()
    services = Services(InvoiceExtractor(client, settings), get_embedder())
    started = time.perf_counter()
    runs = 1
    while pipeline.run_pipeline(document_id, sessions, settings, services):
        runs += 1
    wall = time.perf_counter() - started
    with sessions() as session:
        document = session.get_one(Document, document_id)
        stages = dict(
            session.execute(
                select(ProcessingHistory.stage, func.sum(ProcessingHistory.duration_ms))
                .where(ProcessingHistory.document_id == document_id)
                .group_by(ProcessingHistory.stage)
            ).all()
        )
        invoices = session.scalar(
            select(func.count())
            .select_from(Extraction)
            .where(Extraction.document_id == document_id, Extraction.is_current)
        )
        chunks = session.scalar(
            select(func.count()).select_from(Embedding).where(Embedding.document_id == document_id)
        )
        pages, status = document.page_count, document.status
    return {
        "pages": pages,
        "status": status,
        "invoices_stored": invoices,
        "model_requests_replaced": client.requests,
        "embedding_chunks": chunks,
        "task_runs": runs,
        "wall_s": round(wall, 2),
        "pages_per_s": round(pages / wall, 1),
        "stage_s": {k: round(v / 1000, 2) for k, v in stages.items() if v is not None},
        "peak_memory_mb": peak_mb(),
    }


def run_ocr_test(source: Path, pages: int) -> dict:
    scanned = Path("/tmp/scanned.pdf")
    with pymupdf.open(source) as original, pymupdf.open() as scan:
        for index in range(min(pages, original.page_count)):
            pixmap = original[index].get_pixmap(dpi=SCAN_DPI, colorspace=pymupdf.csGRAY)
            page = scan.new_page(
                width=original[index].rect.width, height=original[index].rect.height
            )
            page.insert_image(page.rect, stream=io.BytesIO(pixmap.tobytes("jpeg")).getvalue())
        scan.save(scanned, garbage=3, deflate=True)
    settings = get_settings()
    started = time.perf_counter()
    results = list(ingest(scanned, "scanned.pdf", settings).pages)
    wall = time.perf_counter() - started
    confidences = [p.ocr_confidence for p in results if p.ocr_confidence is not None]
    expected = _numbers(source, len(results))
    read = _numbers(scanned, len(results), [p.text for p in results])
    return {
        "pages": len(results),
        "ocr_pages": sum(p.method == "ocr" for p in results),
        "wall_s": round(wall, 2),
        "pages_per_s": round(len(results) / wall, 2),
        "mean_confidence": round(sum(confidences) / len(confidences), 1),
        "invoice_numbers_read_correctly": len(expected & read),
        "invoice_numbers_in_pages": len(expected),
        "peak_memory_mb": peak_mb(),
        "cpu_count": os.cpu_count(),
    }


def _numbers(path: Path, pages: int, texts: list[str] | None = None) -> set[str]:
    """Invoice numbers found in the first pages of a file."""
    if texts is None:
        with pymupdf.open(path) as document:
            texts = [document[index].get_text() for index in range(pages)]
    return set(re.findall(r"Invoice Number:\s*([A-Z]+-\d+)", "\n".join(texts)))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("mode", choices=("pipeline", "ocr"))
    parser.add_argument("pdf", type=Path)
    parser.add_argument("--ocr-pages", type=int, default=100)
    arguments = parser.parse_args()
    if arguments.mode == "pipeline":
        result = run_pipeline_test(arguments.pdf)
    else:
        result = run_ocr_test(arguments.pdf, arguments.ocr_pages)
    print(json.dumps(result))


if __name__ == "__main__":
    main()
