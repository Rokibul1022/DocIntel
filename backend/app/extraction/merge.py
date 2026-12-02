"""Combine the results of several extraction passes over one invoice."""

from collections.abc import Iterable

from app.extraction.schema import LLMField, LLMLineItem
from app.extraction.values import normalize_text, parse_amount

CONFLICT_MARGIN = 0.1
HEADER_WORDS = frozenset(
    {"description", "item", "particulars", "qty", "quantity", "unit price", "price", "amount"}
)


def _same(a: object, b: object) -> bool:
    left, right = parse_amount(str(a)), parse_amount(str(b))
    if left is not None and right is not None:
        return left == right
    return normalize_text(str(a)) == normalize_text(str(b))


def merge_field(first: LLMField, second: LLMField) -> tuple[LLMField, bool]:
    """Pick between two passes. Returns (field, conflicted).

    Different values with confidences within 0.1 give null: neither can be trusted.
    """
    if first.value is None:
        return second, False
    if second.value is None:
        return first, False
    better = first if first.confidence >= second.confidence else second
    if _same(first.value, second.value):
        return better, False
    if abs(first.confidence - second.confidence) <= CONFLICT_MARGIN:
        note = f"Passes disagreed: {first.value!s} / {second.value!s}"
        return LLMField(value=None, note=note), True
    return better, False


def is_header_row(item: LLMLineItem) -> bool:
    """A table header repeated on a later page, read as if it were a line item."""
    description = normalize_text(str(item.description.value or ""))
    numbers = (item.quantity.value, item.unit_price.value, item.amount.value)
    has_number = any(parse_amount(str(n)) is not None for n in numbers if n is not None)
    return not has_number and (not description or description in HEADER_WORDS)


def merge_line_items(chunks: Iterable[list[LLMLineItem]]) -> list[LLMLineItem]:
    """Concatenate in page order, dropping repeated header rows."""
    return [item for chunk in chunks for item in chunk if not is_header_row(item)]
