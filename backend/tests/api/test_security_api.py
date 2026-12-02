"""Rate limiting, CORS, response headers and database outages."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from app.core.config import get_settings
from app.core.ratelimit import limiter
from app.db.session import get_db
from tests.conftest import API_KEY


@pytest.fixture
def limited(monkeypatch):
    monkeypatch.setattr(limiter, "enabled", True)
    monkeypatch.setattr(get_settings(), "rate_limit_upload", "2/minute")
    limiter.reset()
    yield
    limiter.reset()


def test_upload_rate_limit(client, limited, fixture_files):
    files = [("files", ("utf8.csv", fixture_files["utf8.csv"].read_bytes()))]

    statuses = [client.post("/api/documents", files=files).status_code for _ in range(3)]

    assert statuses == [202, 202, 429]
    blocked = client.post("/api/documents", files=files)
    assert blocked.json()["error"]["code"] == "RATE_LIMITED"


def test_health_is_not_rate_limited(client, limited):
    assert {client.get("/api/health").status_code for _ in range(20)} == {200}


@pytest.mark.parametrize(
    ("origin", "allowed"), [("http://localhost:3000", True), ("https://evil.example", False)]
)
def test_cors_allowlist(client, origin, allowed):
    response = client.options(
        "/api/documents",
        headers={"Origin": origin, "Access-Control-Request-Method": "GET"},
    )
    assert (response.headers.get("access-control-allow-origin") == origin) is allowed


def test_security_headers(client):
    headers = client.get("/api/health").headers

    assert headers["x-content-type-options"] == "nosniff"
    assert headers["referrer-policy"] == "no-referrer"
    assert headers["cache-control"] == "no-store"


def test_database_outage_gives_a_clean_error(app):
    def down():
        raise OperationalError("SELECT", {}, Exception("password=hunter2 host unreachable"))

    app.dependency_overrides[get_db] = down
    response = TestClient(app, headers={"X-API-Key": API_KEY}).get("/api/documents")

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "DATABASE_UNAVAILABLE"
    assert "hunter2" not in response.text


def test_unexpected_error_hides_details(app):
    def broken():
        raise RuntimeError("internal secret detail")

    app.dependency_overrides[get_db] = broken
    client = TestClient(app, headers={"X-API-Key": API_KEY}, raise_server_exceptions=False)

    response = client.get("/api/documents")

    assert response.status_code == 500
    assert "secret" not in response.text
