"""The embedding model is loaded once, ahead of the first document and search."""

import sys
import threading
import types

from fastapi.testclient import TestClient

from app import main
from app.search.embeddings import SentenceTransformerEmbedder, warm_in_background
from app.workers import celery_app


class Recorder:
    def __init__(self, error: Exception | None = None) -> None:
        self.calls = []
        self.error = error

    def encode(self, texts):
        self.calls.append(list(texts))
        if self.error:
            raise self.error
        return [[0.0] * 384 for _ in texts]


def test_warm_up_uses_the_model_once():
    embedder = Recorder()

    warm_in_background(embedder).join(timeout=5)

    assert embedder.calls == [["warm-up"]]


def test_warm_up_failure_is_not_fatal(caplog):
    warm_in_background(Recorder(RuntimeError("no model"))).join(timeout=5)

    assert "model warm-up failed" in caplog.text


def test_simultaneous_first_uses_load_the_model_once(monkeypatch):
    loads = []
    start = threading.Barrier(4, timeout=5)

    class Model:
        def __init__(self, *args, **kwargs):
            loads.append(1)

    monkeypatch.setitem(
        sys.modules, "sentence_transformers", types.SimpleNamespace(SentenceTransformer=Model)
    )
    embedder = SentenceTransformerEmbedder("name", 8)

    def load():
        start.wait()
        embedder.load()

    threads = [threading.Thread(target=load) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=5)

    assert loads == [1]


def test_api_warms_the_model_at_start(settings, monkeypatch):
    warmed = []
    monkeypatch.setattr(main, "warm_in_background", warmed.append)
    monkeypatch.setattr(main, "get_embedder", lambda: "embedder")

    with TestClient(main.create_app(settings)):
        pass
    with TestClient(main.create_app(settings.model_copy(update={"warm_models": False}))):
        pass

    assert warmed == ["embedder"]


def test_worker_process_warms_the_model(monkeypatch):
    warmed = []
    monkeypatch.setattr(celery_app, "warm_in_background", warmed.append)
    monkeypatch.setattr(celery_app, "get_embedder", lambda: "embedder")
    monkeypatch.setattr(celery_app.settings, "warm_models", True)

    celery_app._warm_worker()

    assert warmed == ["embedder"]
