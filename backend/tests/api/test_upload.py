import hashlib

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.api import health
from app.api.documents import clean_filename
from app.db.models import Document, ProcessingHistory
from app.main import create_app
from app.workers.queue import get_enqueuer
from tests.conftest import API_KEY

HEADERS = {"X-API-Key": API_KEY}


def part(files, name, filename=None):
    return ("files", (filename or name, files[name].read_bytes()))


def stored_files(settings):
    return list(settings.upload_dir.glob("*")) if settings.upload_dir.exists() else []


def count_documents(sessions):
    with sessions() as session:
        return session.scalar(select(func.count()).select_from(Document))


def test_uploads_multiple_files(client, fixture_files, settings, sessions, queued):
    names = ["digital.pdf", "clean.png", "invoice.xlsx", "utf8.csv"]

    response = client.post(
        "/api/documents", headers=HEADERS, files=[part(fixture_files, n) for n in names]
    )

    assert response.status_code == 202
    body = response.json()
    assert [d["filename"] for d in body["documents"]] == names
    assert {d["status"] for d in body["documents"]} == {"queued"}
    assert [str(i) for i in queued] == [d["id"] for d in body["documents"]]
    with sessions() as session:
        document = session.scalar(select(Document).where(Document.filename == "digital.pdf"))
        history = session.scalars(
            select(ProcessingHistory.status)
            .where(ProcessingHistory.document_id == document.id)
            .order_by(ProcessingHistory.id)
        ).all()
    content = fixture_files["digital.pdf"].read_bytes()
    assert str(document.batch_id) == body["batch_id"]
    assert document.sha256 == hashlib.sha256(content).hexdigest()
    assert document.size_bytes == len(content)
    assert document.stored_path != "digital.pdf"
    assert (settings.upload_dir / document.stored_path).read_bytes() == content
    assert history == ["completed", "queued"]


def test_same_file_twice_is_stored_twice(client, fixture_files, sessions):
    for _ in range(2):
        client.post("/api/documents", headers=HEADERS, files=[part(fixture_files, "utf8.csv")])

    assert count_documents(sessions) == 2


def test_empty_file_is_accepted_for_the_worker_to_fail(client, fixture_files):
    response = client.post(
        "/api/documents", headers=HEADERS, files=[part(fixture_files, "zero.pdf")]
    )
    assert response.status_code == 202


@pytest.mark.parametrize("headers", [{}, {"X-API-Key": "wrong"}])
def test_requires_api_key(anonymous, fixture_files, sessions, headers):
    response = anonymous.post(
        "/api/documents", headers=headers, files=[part(fixture_files, "utf8.csv")]
    )

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "UNAUTHORIZED"
    assert count_documents(sessions) == 0


def test_unset_api_key_rejects_everything(app, settings, fixture_files):
    settings.api_key = type(settings.api_key)("")
    response = TestClient(app).post(
        "/api/documents", headers={"X-API-Key": ""}, files=[part(fixture_files, "utf8.csv")]
    )
    assert response.status_code == 401


@pytest.mark.parametrize(
    ("name", "upload_as"),
    [("utf8.csv", "script.exe"), ("png_named.pdf", None), ("digital.pdf", "report.png")],
)
def test_one_bad_type_rejects_the_whole_request(
    client, fixture_files, settings, sessions, queued, name, upload_as
):
    files = [part(fixture_files, "utf8.csv"), part(fixture_files, name, upload_as)]

    response = client.post("/api/documents", headers=HEADERS, files=files)

    assert response.status_code == 415
    error = response.json()["error"]
    assert error["code"] == "UNSUPPORTED_TYPE"
    assert error["detail"]["filename"] == (upload_as or name)
    assert count_documents(sessions) == 0
    assert stored_files(settings) == []
    assert queued == []


def test_oversize_file(client, settings, sessions):
    settings.max_upload_mb = 1
    big = b"a,b\n" + b"1,2\n" * 300_000

    response = client.post("/api/documents", headers=HEADERS, files=[("files", ("big.csv", big))])

    assert response.status_code == 413
    assert response.json()["error"]["code"] == "FILE_TOO_LARGE"
    assert stored_files(settings) == []
    assert count_documents(sessions) == 0


def test_oversize_request_is_refused_by_content_length(settings, sessions):
    small = settings.model_copy(update={"max_upload_mb": 1, "max_files_per_request": 1})
    client = TestClient(create_app(small))

    response = client.post(
        "/api/documents", headers=HEADERS, files=[("files", ("big.csv", b"a" * 3_000_000))]
    )

    assert response.status_code == 413


def test_too_many_files(client, fixture_files, settings):
    settings.max_files_per_request = 2

    response = client.post(
        "/api/documents", headers=HEADERS, files=[part(fixture_files, "utf8.csv")] * 3
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "TOO_MANY_FILES"


def test_no_files(client):
    response = client.post("/api/documents", headers=HEADERS)

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


def test_queue_failure_is_recorded_not_dropped(app, client, fixture_files, sessions):
    def broken(document_id):
        raise ConnectionError("redis is down")

    app.dependency_overrides[get_enqueuer] = lambda: broken

    response = client.post(
        "/api/documents", headers=HEADERS, files=[part(fixture_files, "utf8.csv")]
    )

    assert response.status_code == 202
    assert response.json()["documents"][0]["status"] == "failed"
    with sessions() as session:
        document = session.scalar(select(Document))
    assert document.error_code == "QUEUE_UNAVAILABLE"


def test_unknown_route_uses_error_format(client):
    response = client.get("/api/nope")

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "NOT_FOUND"


def test_health(client):
    response = client.get("/api/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "db": "ok", "redis": "ok"}


def test_health_reports_unavailable_dependency(app, client):
    app.dependency_overrides[health.check_redis] = lambda: "unavailable"

    response = client.get("/api/health")

    assert response.status_code == 503
    assert response.json()["error"]["detail"] == {"db": "ok", "redis": "unavailable"}


@pytest.mark.parametrize(
    ("raw", "cleaned"),
    [
        ("../../etc/passwd.csv", "passwd.csv"),
        (r"C:\temp\invoice.pdf", "invoice.pdf"),
        ("bad\x00\nname.pdf", "badname.pdf"),
        ("", "unnamed"),
        ("a" * 300 + ".pdf", "a" * 251 + ".pdf"),
    ],
)
def test_clean_filename(raw, cleaned):
    assert clean_filename(raw) == cleaned
