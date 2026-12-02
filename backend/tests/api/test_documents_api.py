"""List, detail, result, text, file, reprocess and batch endpoints."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import update

from app.db.models import Document, DocumentStatus
from tests.fixtures.make_fixtures import invoice_lines

UNKNOWN = "00000000-0000-0000-0000-000000000000"


@pytest.fixture
def library(add_file, add_document, process, invoice_pdf, sessions):
    """A done PDF, a two-invoice PDF needing review, and a failed file."""
    done = add_file(invoice_pdf("done.pdf", invoice_lines("INV-100")))
    mixed = add_file(
        invoice_pdf(
            "batch.pdf",
            invoice_lines("INV-201", supplier="Globex Inc", date="2026-04-01", total="199.10"),
            invoice_lines("INV-202", supplier="Globex Inc", date="2026-05-01", total="500.00"),
        )
    )
    failed = add_document("garbage.pdf")
    for document_id in (done, mixed, failed):
        process(document_id)
    return {"done": str(done), "mixed": str(mixed), "failed": str(failed)}


def ids(response):
    return {item["id"] for item in response.json()["items"]}


def test_list_shows_summaries(client, library):
    body = client.get("/api/documents").json()

    assert body["total"] == 3
    items = {item["id"]: item for item in body["items"]}
    done = items[library["done"]]
    assert (done["status"], done["invoice_count"], done["error_count"]) == ("done", 1, 0)
    assert done["invoice"]["invoice_number"] == "INV-100"
    assert done["invoice"]["total"] == "199.10"
    mixed = items[library["mixed"]]
    assert (mixed["status"], mixed["invoice_count"]) == ("needs_review", 2)
    assert mixed["error_count"] == 1  # the second total does not add up
    assert items[library["failed"]]["error_code"] == "CORRUPT_FILE"


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("status=done", {"done"}),
        ("status=failed", {"failed"}),
        ("needs_review=true", {"mixed"}),
        ("needs_review=false", {"done", "failed"}),
        ("supplier=globex", {"mixed"}),
        ("invoice_number=inv-10", {"done"}),
        ("from=2026-04-15", {"mixed"}),
        ("to=2026-03-31", {"done"}),
        ("supplier=globex&to=2026-04-15", {"mixed"}),
        ("supplier=acme&from=2026-04-01", set()),
        ("supplier=%25", set()),  # wildcards are literal text
    ],
)
def test_list_filters(client, library, query, expected):
    response = client.get(f"/api/documents?{query}")

    assert ids(response) == {library[name] for name in expected}
    assert response.json()["total"] == len(expected)


def test_filtered_list_previews_the_matching_invoice(client, library):
    body = client.get("/api/documents?invoice_number=INV-202").json()
    assert body["items"][0]["invoice"]["invoice_number"] == "INV-202"


def test_list_paging(client, library):
    first = client.get("/api/documents?size=2&page=1").json()
    second = client.get("/api/documents?size=2&page=2").json()

    assert (len(first["items"]), len(second["items"]), second["total"]) == (2, 1, 3)


@pytest.mark.parametrize(
    "query", ["status=bogus", "page=0", "size=101", "from=notadate", "needs_review=maybe"]
)
def test_list_rejects_bad_parameters(client, query):
    response = client.get(f"/api/documents?{query}")

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


def test_detail_includes_history(client, library):
    body = client.get(f"/api/documents/{library['done']}").json()

    assert body["filename"] == "done.pdf"
    assert len(body["sha256"]) == 64
    assert body["history"][-1]["stage"] == "index"
    assert "stored_path" not in body


def test_result(client, library):
    body = client.get(f"/api/documents/{library['mixed']}/result").json()

    assert (body["invoice_count"], body["review_count"], body["total"]) == (2, 1, 2)
    first, second = body["invoices"]
    assert first["fields"]["invoice_number"]["value"] == "INV-201"
    assert first["fields"]["total"]["evidence"] == "Total: 199.10"
    assert first["line_items"][0]["amount"] == "100.00"
    assert first["needs_review"] is False
    assert second["needs_review"] is True
    assert [e["rule"] for e in second["validation_errors"]] == ["R07"]
    assert second["cross_checks"][0]["result"] == "no_counterpart"


@pytest.mark.parametrize(
    ("query", "numbers", "total"),
    [
        ("invoice_index=2", ["INV-202"], 1),
        ("review_only=true", ["INV-202"], 1),
        ("size=1&page=2", ["INV-202"], 2),
        ("size=1&page=3", [], 2),
    ],
)
def test_result_selection(client, library, query, numbers, total):
    body = client.get(f"/api/documents/{library['mixed']}/result?{query}").json()

    found = [i["fields"]["invoice_number"]["value"] for i in body["invoices"]]
    assert (found, body["total"]) == (numbers, total)


def test_result_of_failed_document_is_empty(client, library):
    body = client.get(f"/api/documents/{library['failed']}/result").json()
    assert (body["status"], body["invoices"]) == ("failed", [])


def test_result_unknown_invoice(client, library):
    response = client.get(f"/api/documents/{library['done']}/result?invoice_index=9")
    assert response.status_code == 404


def test_text(client, library):
    body = client.get(f"/api/documents/{library['mixed']}/text?size=1&page=2").json()

    assert body["total"] == 2
    assert body["pages"][0]["page_no"] == 2
    assert "INV-202" in body["pages"][0]["text"]
    later = client.get(f"/api/documents/{library['mixed']}/text?start_page=2").json()
    assert [p["page_no"] for p in later["pages"]] == [2]


def test_file_download(client, library):
    response = client.get(f"/api/documents/{library['done']}/file")

    assert response.status_code == 200
    assert response.content.startswith(b"%PDF-")
    assert response.headers["content-type"] == "application/pdf"
    assert response.headers["content-disposition"].startswith("inline")
    assert response.headers["x-content-type-options"] == "nosniff"


def test_file_cannot_escape_the_upload_folder(client, library, sessions, settings):
    secret = settings.upload_dir.parent / "secret.txt"
    secret.write_text("secret")
    with sessions.begin() as session:
        session.execute(update(Document).values(stored_path="../secret.txt"))

    response = client.get(f"/api/documents/{library['done']}/file")

    assert response.status_code == 404
    assert b"secret" not in response.content


@pytest.mark.parametrize("path", ["", "/result", "/text", "/file"])
def test_unknown_document_is_404(client, path):
    response = client.get(f"/api/documents/{UNKNOWN}{path}")

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "NOT_FOUND"


def test_bad_id_is_422(client):
    assert client.get("/api/documents/abc").status_code == 422


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("get", "/api/documents"),
        ("get", f"/api/documents/{UNKNOWN}"),
        ("get", f"/api/documents/{UNKNOWN}/result"),
        ("get", f"/api/documents/{UNKNOWN}/text"),
        ("get", f"/api/documents/{UNKNOWN}/file"),
        ("patch", f"/api/documents/{UNKNOWN}/result"),
        ("post", f"/api/documents/{UNKNOWN}/reprocess"),
        ("post", "/api/jobs/reprocess-failed"),
        ("get", f"/api/batches/{UNKNOWN}"),
        ("get", "/api/search?q=x"),
    ],
)
def test_every_endpoint_requires_the_api_key(anonymous, method, path):
    response = getattr(anonymous, method)(path)

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "UNAUTHORIZED"


def test_reprocess(client, library, queued):
    response = client.post(f"/api/documents/{library['failed']}/reprocess")

    assert response.status_code == 202
    assert response.json()["status"] == "queued"
    assert [str(i) for i in queued] == [library["failed"]]


def test_reprocess_busy_document(client, library, sessions, queued):
    with sessions.begin() as session:
        session.get_one(Document, uuid.UUID(library["done"])).status = DocumentStatus.EXTRACTING

    response = client.post(f"/api/documents/{library['done']}/reprocess")

    assert response.status_code == 409
    assert queued == []


def test_stuck_document_can_be_reprocessed(client, library, sessions, settings):
    long_ago = datetime.now(UTC) - timedelta(seconds=settings.task_time_limit + 60)
    with sessions.begin() as session:
        session.execute(
            update(Document)
            .where(Document.id == uuid.UUID(library["done"]))
            .values(status="extracting", updated_at=long_ago)
        )

    assert client.post(f"/api/documents/{library['done']}/reprocess").status_code == 202


def test_reprocess_unknown(client):
    assert client.post(f"/api/documents/{UNKNOWN}/reprocess").status_code == 404


def test_reprocess_failed(client, library, queued):
    body = client.post("/api/jobs/reprocess-failed").json()

    assert body == {"count": 1, "ids": [library["failed"]]}
    assert len(queued) == 1
    assert client.post("/api/jobs/reprocess-failed").json()["count"] == 0


def test_batch_progress(client, fixture_files):
    files = [("files", (n, fixture_files[n].read_bytes())) for n in ("utf8.csv", "utf16.csv")]
    batch_id = client.post("/api/documents", files=files).json()["batch_id"]

    body = client.get(f"/api/batches/{batch_id}").json()

    assert (body["total"], body["finished"], body["progress"], body["done"]) == (2, 0, 0, False)
    assert body["counts"] == {"queued": 2}


def test_finished_batch(client, library, sessions):
    batch_id = uuid.uuid4()
    with sessions.begin() as session:
        session.execute(update(Document).values(batch_id=batch_id))

    body = client.get(f"/api/batches/{batch_id}").json()

    assert (body["done"], body["progress"]) == (True, 100)
    assert body["counts"] == {"done": 1, "needs_review": 1, "failed": 1}


def test_unknown_batch(client):
    assert client.get(f"/api/batches/{UNKNOWN}").status_code == 404
