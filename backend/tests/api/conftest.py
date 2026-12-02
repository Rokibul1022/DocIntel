import pytest
from fastapi.testclient import TestClient

from app.api import health
from app.db.session import get_db
from app.main import create_app
from app.search.embeddings import get_embedder
from app.workers.queue import get_enqueuer
from tests.conftest import API_KEY
from tests.fakes import FakeEmbedder


@pytest.fixture
def queued():
    return []


@pytest.fixture
def app(settings, sessions, queued):
    application = create_app(settings)

    def database():
        with sessions() as session:
            yield session

    application.dependency_overrides[get_db] = database
    application.dependency_overrides[get_enqueuer] = lambda: queued.append
    application.dependency_overrides[get_embedder] = FakeEmbedder
    application.dependency_overrides[health.check_redis] = lambda: "ok"
    return application


@pytest.fixture
def client(app):
    """A client that sends the API key."""
    return TestClient(app, headers={"X-API-Key": API_KEY})


@pytest.fixture
def anonymous(app):
    return TestClient(app)
