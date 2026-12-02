"""Shared fixtures. Database tests use a separate `<name>_test` database."""

import hashlib
import os
import shutil
import uuid
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, make_url, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import sessionmaker

from app.core.config import Settings
from app.core.ratelimit import limiter
from app.db.models import Document, DocumentStatus
from app.extraction.extract import InvoiceExtractor
from app.ingestion.filetype import MIME_TYPES
from app.workers import pipeline
from app.workers.history import add_history
from app.workers.stages import Services
from tests.fakes import FakeClient, FakeEmbedder
from tests.fixtures.make_fixtures import make_all, text_pdf

ALEMBIC_INI = Path(__file__).resolve().parents[1] / "alembic.ini"
API_KEY = "test-api-key"


def _skip_or_fail(variable: str, reason: str) -> None:
    if os.environ.get(variable):
        pytest.fail(reason)
    pytest.skip(reason)


@pytest.fixture(scope="session")
def fixture_files(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    return make_all(tmp_path_factory.mktemp("fixtures"))


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(
        _env_file=None,
        upload_dir=tmp_path / "uploads",
        api_key=API_KEY,
        groq_api_key="test-groq-key",
    )


@pytest.fixture(autouse=True)
def no_rate_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    """Rate limiting is switched off except in the tests that exercise it."""
    monkeypatch.setattr(limiter, "enabled", False)


@pytest.fixture
def llm() -> FakeClient:
    return FakeClient()


@pytest.fixture
def services(llm: FakeClient, settings: Settings) -> Services:
    return Services(extractor=InvoiceExtractor(llm, settings), embedder=FakeEmbedder())


@pytest.fixture(scope="session")
def tesseract() -> None:
    if shutil.which("tesseract") is None:
        _skip_or_fail("REQUIRE_TESSERACT", "Tesseract is not installed (runs in Docker).")


@pytest.fixture(scope="session")
def test_database_url() -> str:
    """Create the test database if needed and migrate it from scratch."""
    base = make_url(os.environ.get("TEST_DATABASE_URL") or Settings().database_url)
    name = base.database if base.database.endswith("_test") else f"{base.database}_test"
    admin = create_engine(
        base.set(database="postgres"),
        isolation_level="AUTOCOMMIT",
        connect_args={"connect_timeout": 3},
    )
    try:
        with admin.connect() as connection:
            exists = connection.scalar(
                text("SELECT 1 FROM pg_database WHERE datname = :name"), {"name": name}
            )
            if not exists:
                quoted = connection.dialect.identifier_preparer.quote(name)
                connection.exec_driver_sql(f"CREATE DATABASE {quoted}")
    except OperationalError:
        _skip_or_fail("REQUIRE_DB", "PostgreSQL is not reachable (runs in Docker).")
    finally:
        admin.dispose()

    url = base.set(database=name).render_as_string(hide_password=False)
    config = Config(str(ALEMBIC_INI))
    config.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    command.downgrade(config, "base")
    command.upgrade(config, "head")
    return url


@pytest.fixture
def sessions(test_database_url: str):
    engine = create_engine(test_database_url)
    with engine.begin() as connection:
        connection.execute(
            text(
                "TRUNCATE documents, document_pages, extractions, line_items, validation_errors, "
                "corrections, processing_history, embeddings, cross_checks "
                "RESTART IDENTITY CASCADE"
            )
        )
    yield sessionmaker(engine, expire_on_commit=False)
    engine.dispose()


@pytest.fixture
def add_file(sessions, settings):
    """Store a file as an upload would and return its document id (status queued)."""
    settings.upload_dir.mkdir(parents=True, exist_ok=True)

    def add(source: Path, filename: str | None = None, sha256: str | None = None) -> uuid.UUID:
        document_id = uuid.uuid4()
        filename = filename or source.name
        stored = f"{document_id.hex}{source.suffix}"
        shutil.copy(source, settings.upload_dir / stored)
        with sessions.begin() as session:
            session.add(
                Document(
                    id=document_id,
                    filename=filename,
                    stored_path=stored,
                    file_type=source.suffix[1:],
                    mime=MIME_TYPES.get(source.suffix[1:]),
                    sha256=sha256 or hashlib.sha256(source.read_bytes()).hexdigest(),
                    status=DocumentStatus.QUEUED,
                )
            )
            session.flush()
            add_history(session, document_id, "queue", "queued")
        return document_id

    return add


@pytest.fixture
def add_document(add_file, fixture_files):
    return lambda name: add_file(fixture_files[name])


@pytest.fixture
def process(sessions, settings, services):
    """Run the pipeline to the end, following continuation requests like the worker does."""

    def run(document_id: uuid.UUID, using: Settings | None = None) -> int:
        runs = 1
        while pipeline.run_pipeline(document_id, sessions, using or settings, services):
            runs += 1
            assert runs < 100, "the pipeline never finished"
        return runs

    return run


@pytest.fixture
def csv_file(tmp_path: Path):
    def write(name: str, rows: list[str]) -> Path:
        path = tmp_path / name
        path.write_text("".join(f"{row}\n" for row in rows), encoding="utf-8")
        return path

    return write


@pytest.fixture
def invoice_pdf(tmp_path: Path):
    """A digital PDF with one invoice per page."""

    def write(name: str, *pages: list[str]) -> Path:
        path = tmp_path / name
        text_pdf(path, list(pages))
        return path

    return write
