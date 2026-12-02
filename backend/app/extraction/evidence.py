"""Evidence post-check: keep a value only if it can be found in the source text."""

import re
from collections.abc import Sequence
from datetime import date
from decimal import Decimal

from app.extraction.schema import LLMCell, LLMField, LLMLineItem
from app.extraction.types import (
    AMBIGUOUS_DATE,
    EVIDENCE_CHARS,
    LINE_NUMBER_FIELDS,
    MONEY_FIELDS,
    UNPARSEABLE,
    UNVERIFIED,
    LineItemResult,
    ResolvedField,
    SourcePage,
)
from app.extraction.values import (
    contains_number,
    currency_in_text,
    find_dates,
    normalize_text,
    parse_amount,
    parse_date,
)

AMBIGUOUS_CONFIDENCE = 0.5


def clip(line: str) -> str:
    return " ".join(line.split())[:EVIDENCE_CHARS]


def invoice_number_pattern(value: str) -> re.Pattern[str]:
    """Match the number allowing different spacing or punctuation between its parts."""
    parts = re.findall(r"[^\W_]+", value.casefold())
    body = r"[\s\-/_.#]*".join(map(re.escape, parts))
    return re.compile(rf"(?<![^\W_]){body}(?![^\W_])")


def _has_text(source: str, value: str) -> bool:
    return normalize_text(value) in normalize_text(source)


def _matcher(name: str, value: object):
    """Return a predicate telling whether a piece of source text supports the value."""
    if name == "invoice_number":
        pattern = invoice_number_pattern(str(value))
        return lambda text: bool(pattern.search(normalize_text(text)))
    if isinstance(value, Decimal):
        return lambda text: contains_number(text, value)
    if isinstance(value, date):
        return lambda text: any(match.value == value for match in find_dates(text))
    if name == "currency":
        return lambda text: currency_in_text(str(value), text)
    return lambda text: _has_text(text, str(value))


def locate(
    name: str, value: object, pages: Sequence[SourcePage], claimed: str | None = None
) -> tuple[int, str] | None:
    """Find where the value is written. Prefers the model's own evidence if it is real.

    Returns (page number, source snippet), or None when the value is not in the source.
    """
    if name == "invoice_number" and not re.search(r"[^\W_]", str(value)):
        return None  # punctuation alone would match anywhere
    supports = _matcher(name, value)
    if claimed and supports(claimed):
        for page in pages:
            if _has_text(page.text, claimed):
                return page.page_no, clip(claimed)
    for page in pages:
        for line in page.text.splitlines():
            if supports(line):
                return page.page_no, clip(line)
    for page in pages:  # values broken across lines
        if supports(page.text):
            return page.page_no, clip(claimed or str(value))
    return None


def _coerce(name: str, raw: object) -> tuple[object, bool]:
    """Convert the raw LLM value to the field's type. Returns (value, ambiguous date)."""
    if name in MONEY_FIELDS or name in LINE_NUMBER_FIELDS:
        if isinstance(raw, Decimal | int) and not isinstance(raw, bool):
            return Decimal(raw), False
        return parse_amount(str(raw)), False
    text = " ".join(str(raw).split())
    if name == "invoice_date":
        parsed, ambiguous = parse_date(text)
        return parsed, ambiguous
    if name == "currency":
        code = text.upper()
        return (code if re.fullmatch(r"[A-Z]{3}", code) else None), False
    return text or None, False


def verify_field(name: str, field: LLMField, pages: Sequence[SourcePage]) -> ResolvedField:
    if field.value is None:
        return ResolvedField(note=field.note)
    value, _ = _coerce(name, field.value)
    if value is None:
        return ResolvedField(
            note="The value could not be read as the expected type.",
            flags=[UNPARSEABLE],
            rejected_value=str(field.value),
        )
    found = locate(name, value, pages, field.evidence)
    if found is None:
        return ResolvedField(
            note="Not found in the document text.",
            flags=[UNVERIFIED],
            rejected_value=str(field.value),
        )
    page, evidence = found
    resolved = ResolvedField(value, field.confidence, evidence, page, field.note)
    if isinstance(value, date):
        matches = [m for text in pages for m in find_dates(text.text) if m.value == value]
        if matches and all(match.ambiguous for match in matches):
            resolved.flags.append(AMBIGUOUS_DATE)
            resolved.confidence = min(resolved.confidence, AMBIGUOUS_CONFIDENCE)
            resolved.note = "Day and month could be read either way."
    return resolved


def _words_on_one_line(value: str, pages: Sequence[SourcePage]) -> tuple[int, str] | None:
    """Table layouts can reorder cells: accept a description whose words share a line."""
    words = set(normalize_text(value).split())
    for page in pages:
        for line in page.text.splitlines():
            if words and words <= set(normalize_text(line).split()):
                return page.page_no, clip(line)
    return None


def verify_line_item(item: LLMLineItem, pages: Sequence[SourcePage]) -> LineItemResult:
    result = LineItemResult(confidence=item.confidence)
    line_pages = list(pages)

    cell: LLMCell = item.description
    if cell.value is not None:
        text = " ".join(str(cell.value).split())
        found = locate("description", text, pages, cell.evidence) or _words_on_one_line(text, pages)
        if found:
            result.description = text
            result.page, result.evidence = found
            # Check this row's numbers on the same page first.
            line_pages.sort(key=lambda page: page.page_no != result.page)
        else:
            result.flags["description"] = [UNVERIFIED]

    for name in LINE_NUMBER_FIELDS:
        cell = getattr(item, name)
        if cell.value is None:
            continue
        value, _ = _coerce(name, cell.value)
        if value is None:
            result.flags[name] = [UNPARSEABLE]
            continue
        found = locate(name, value, line_pages, cell.evidence)
        if found is None:
            result.flags[name] = [UNVERIFIED]
            continue
        setattr(result, name, value)
        if result.page is None:
            result.page, result.evidence = found
    return result
