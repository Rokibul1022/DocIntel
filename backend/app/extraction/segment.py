"""Split a multi-invoice file into one page range per invoice. No LLM calls."""

import re
from collections.abc import Sequence
from dataclasses import dataclass

from app.extraction.types import SourcePage
from app.extraction.values import normalize_key

_TOKEN = r"(?=[A-Z0-9\-/_.]*\d)([A-Z0-9][A-Z0-9\-/_.]{1,40})"
NUMBER_PATTERNS = (
    re.compile(
        r"\b(?:invoice|inv|bill)\s*(?:number\b|num\b\.?|no\b\.?|id\b|#)\s*[:#.\-]*[ \t]*\n?[ \t]*"
        + _TOKEN,
        re.IGNORECASE,
    ),
    re.compile(r"\binvoice\s*[:#]\s*" + _TOKEN, re.IGNORECASE),
)
# "Original invoice no." on a credit note refers to a different invoice.
REFERENCE_WORDS = re.compile(
    r"(?:original|ref|reference|against|previous|related)\W*$", re.IGNORECASE
)
FIRST_PAGE = re.compile(r"\bpage\s*:?\s*1\s*(?:of|/)\s*\d+", re.IGNORECASE)


@dataclass(frozen=True)
class Segment:
    index: int  # 1-based position of the invoice in the file
    pages: list[SourcePage]


def invoice_number_on(text: str) -> str | None:
    """The first invoice number the page announces, normalized for comparison."""
    matches = sorted(
        (match for pattern in NUMBER_PATTERNS for match in pattern.finditer(text)),
        key=lambda match: match.start(),
    )
    for match in matches:
        if not REFERENCE_WORDS.search(text[max(0, match.start() - 20) : match.start()]):
            return normalize_key(match.group(1))
    return None


def segment_pages(pages: Sequence[SourcePage]) -> list[Segment]:
    """Start a new invoice when a page shows a different number, or a new "Page 1 of N".

    Pages without a number continue the current invoice. If the heuristic misses a boundary,
    the model reports multiple invoices and the record is sent to review.
    """
    groups: list[list[SourcePage]] = []
    current_number: str | None = None
    for page in pages:
        number = invoice_number_on(page.text)
        changed = number is not None and current_number is not None and number != current_number
        restarted = bool(FIRST_PAGE.search(page.text)) and (number is None or changed)
        if not groups or changed or (restarted and current_number is not None):
            groups.append([page])
            current_number = number
        else:
            groups[-1].append(page)
            current_number = current_number or number
    return [Segment(index, group) for index, group in enumerate(groups, start=1)]
