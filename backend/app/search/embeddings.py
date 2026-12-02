"""Sentence embeddings (all-MiniLM-L6-v2, 384 dimensions) and text chunking."""

import logging
import threading
from collections.abc import Sequence
from functools import lru_cache
from typing import Protocol

from app.core.config import get_settings

logger = logging.getLogger(__name__)


class Embedder(Protocol):
    def encode(self, texts: Sequence[str]) -> list[list[float]]: ...


class SentenceTransformerEmbedder:
    """Loads the model on first use, inside the process that needs it."""

    def __init__(self, model_name: str, batch_size: int) -> None:
        self.model_name = model_name
        self.batch_size = batch_size
        self._model = None
        self._loading = threading.Lock()

    def load(self) -> None:
        """Load the model once, even if a warm-up and a request ask at the same moment."""
        with self._loading:
            if self._model is None:
                from sentence_transformers import SentenceTransformer

                self._model = SentenceTransformer(self.model_name, device="cpu")

    def encode(self, texts: Sequence[str]) -> list[list[float]]:
        self.load()
        vectors = self._model.encode(
            list(texts),
            batch_size=self.batch_size,
            normalize_embeddings=True,
            show_progress_bar=False,
        )
        return vectors.tolist()


@lru_cache
def get_embedder() -> Embedder:
    settings = get_settings()
    return SentenceTransformerEmbedder(settings.embedding_model, settings.embedding_batch_size)


def warm_in_background(embedder: Embedder) -> threading.Thread:
    """Use the model once on a separate thread, so start-up is not delayed."""

    def warm() -> None:
        try:
            embedder.encode(["warm-up"])
        except Exception as exc:  # a failure here is retried by the first real use
            logger.warning("model warm-up failed", extra={"error_type": type(exc).__name__})

    thread = threading.Thread(target=warm, name="model-warm-up", daemon=True)
    thread.start()
    return thread


def chunk_text(text: str, size: int, overlap: int) -> list[str]:
    """Overlapping chunks of at most `size` characters, broken between words."""
    words = text.split()
    chunks: list[str] = []
    current: list[str] = []
    length = 0
    for word in words:
        word = word[:size]
        if current and length + len(word) + 1 > size:
            chunks.append(" ".join(current))
            kept: list[str] = []
            kept_length = 0
            for previous in reversed(current):
                if kept_length + len(previous) + 1 > overlap:
                    break
                kept.insert(0, previous)
                kept_length += len(previous) + 1
            current, length = kept, kept_length
            if length + len(word) + 1 > size:
                current, length = [], 0
        current.append(word)
        length += len(word) + 1
    if current:
        chunks.append(" ".join(current))
    return chunks
