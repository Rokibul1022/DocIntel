"""Combine ranked lists with reciprocal rank fusion."""

from collections.abc import Sequence

from app.search.types import Hit

RRF_K = 60


def fuse(rankings: Sequence[Sequence[Hit]], limit: int) -> list[Hit]:
    """Score each page by the sum of 1 / (60 + rank) over the lists that contain it.

    Snippets come from the earliest list, so pass keyword results first.
    """
    fused: dict[tuple, Hit] = {}
    for ranking in rankings:
        for rank, hit in enumerate(ranking, start=1):
            share = 1.0 / (RRF_K + rank)
            if existing := fused.get(hit.key):
                existing.score += share
                existing.matched = tuple(dict.fromkeys(existing.matched + hit.matched))
            else:
                fused[hit.key] = Hit(hit.document_id, hit.page_no, hit.snippet, share, hit.matched)
    return sorted(fused.values(), key=lambda hit: -hit.score)[:limit]
