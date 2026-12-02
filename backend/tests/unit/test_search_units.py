import importlib.util
import os
import uuid

import pytest

from app.search.embeddings import SentenceTransformerEmbedder, chunk_text
from app.search.hybrid import fuse
from app.search.types import Hit


def test_chunks_are_bounded_overlap_and_keep_every_word():
    words = [f"word{n}" for n in range(300)]

    chunks = chunk_text(" ".join(words), size=200, overlap=50)

    assert all(len(chunk) <= 200 for chunk in chunks)
    assert {w for chunk in chunks for w in chunk.split()} == set(words)
    assert set(chunks[0].split()) & set(chunks[1].split())


def test_chunk_edge_cases():
    assert chunk_text("   ", 100, 10) == []
    assert chunk_text("short text", 100, 10) == ["short text"]
    assert chunk_text("x" * 500, 100, 10) == ["x" * 100]


def hit(document, page, matched):
    return Hit(document, page, matched, 0.0, (matched,))


def test_reciprocal_rank_fusion_rewards_agreement():
    a, b, c = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    keyword = [hit(a, 1, "keyword"), hit(b, 1, "keyword")]
    semantic = [hit(c, 1, "semantic"), hit(b, 1, "semantic")]

    fused = fuse([keyword, semantic], limit=10)

    assert fused[0].document_id == b
    assert fused[0].matched == ("keyword", "semantic")
    assert fused[0].snippet == "keyword"
    assert fused[0].score == pytest.approx(2 / 62)
    assert len(fuse([keyword, semantic], limit=2)) == 2


def test_real_embedding_model():
    if importlib.util.find_spec("sentence_transformers") is None:
        if os.environ.get("REQUIRE_EMBEDDINGS"):
            pytest.fail("sentence-transformers is not installed")
        pytest.skip("sentence-transformers is not installed (runs in Docker).")
    embedder = SentenceTransformerEmbedder("sentence-transformers/all-MiniLM-L6-v2", 8)

    laptop, computer, banana = embedder.encode(
        ["Invoice for a laptop computer", "Bill for notebook PCs", "Fresh bananas, 2 kg"]
    )

    similarity = lambda a, b: sum(x * y for x, y in zip(a, b, strict=True))  # noqa: E731
    assert len(laptop) == 384
    assert similarity(laptop, computer) > similarity(laptop, banana)
