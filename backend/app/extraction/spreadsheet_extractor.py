"""Map spreadsheet columns to invoice fields by rule; ask the LLM only when ambiguous."""

import json
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from difflib import SequenceMatcher

from app.extraction.evidence import clip
from app.extraction.extract import CREDIT_NOTE, InvoiceExtractor
from app.extraction.prompts import HEADER_MAPPING_SYSTEM, HEADER_MAPPING_TEMPLATE
from app.extraction.schema import HeaderMapping
from app.extraction.types import (
    AMBIGUOUS_DATE,
    CONFLICTING,
    FIELD_NAMES,
    LINE_NUMBER_FIELDS,
    MONEY_FIELDS,
    UNPARSEABLE,
    InvoiceResult,
    LineItemResult,
    ResolvedField,
    SourcePage,
    empty_fields,
)
from app.extraction.values import CURRENCY_SYMBOLS, normalize_key, parse_amount, parse_date
from app.ingestion.spreadsheet import Sheet, row_line

SYNONYMS: dict[str, tuple[str, ...]] = {
    "invoice_number": (
        "invoice no",
        "invoice number",
        "invoice #",
        "invoice num",
        "invoice id",
        "inv no",
        "inv #",
        "bill no",
        "invoice",
    ),
    "invoice_date": ("invoice date", "date", "bill date", "inv date"),
    "supplier_name": ("supplier", "supplier name", "vendor", "vendor name", "seller"),
    "customer_name": ("customer", "customer name", "client", "bill to", "billed to", "buyer"),
    "description": (
        "description",
        "item",
        "item description",
        "product",
        "product name",
        "details",
        "particulars",
        "service",
    ),
    "quantity": ("quantity", "qty", "units"),
    "unit_price": ("unit price", "price", "rate", "unit cost"),
    "amount": ("amount", "line total", "line amount"),
    "subtotal": ("subtotal", "sub total", "net amount", "net total"),
    "tax": ("tax", "vat", "gst", "tax amount", "vat amount"),
    "total": ("total", "grand total", "invoice total", "total amount", "amount due", "total due"),
    "currency": ("currency", "ccy", "currency code"),
}
LOOKUP = {synonym: name for name, synonyms in SYNONYMS.items() for synonym in synonyms}
DOCUMENT_LEVEL = frozenset(FIELD_NAMES)
LINE_LEVEL = frozenset({"description", *LINE_NUMBER_FIELDS})
KEY_VALUE_TITLES = frozenset({"label", "field", "key", "item", "name"})
FUZZY_THRESHOLD = 0.85
LLM_CONFIDENCE = 0.8
MAPPING_OUTPUT_TOKENS = 1200
SAMPLE_ROWS = 5


def clean_header(text: str) -> str:
    """Lower-case a header and drop punctuation, units in brackets and numbering."""
    text = re.sub(r"\([^)]*\)", " ", text.casefold())
    text = re.sub(r"[^\w#]+|_", " ", text)
    return " ".join(text.split())


def match_header(text: str) -> str | None:
    header = clean_header(text)
    if not header:
        return None
    if header in LOOKUP:
        return LOOKUP[header]
    score, synonym = max(
        (SequenceMatcher(None, header, candidate).ratio(), candidate) for candidate in LOOKUP
    )
    return LOOKUP[synonym] if score >= FUZZY_THRESHOLD else None


@dataclass
class Found:
    """One value read from a cell, with where it came from."""

    raw: str
    evidence: str
    page: int | None
    confidence: float = 1.0


@dataclass
class Draft:
    number: str | None = None
    values: dict[str, list[Found]] = field(default_factory=dict)
    line_items: list[LineItemResult] = field(default_factory=list)
    pages: set[int] = field(default_factory=set)

    def add(self, name: str, found: Found) -> None:
        if found.raw:
            self.values.setdefault(name, []).append(found)

    def absorb(self, other: "Draft") -> None:
        for name, values in other.values.items():
            self.values.setdefault(name, []).extend(values)
        self.line_items.extend(other.line_items)
        self.pages |= other.pages


class PageIndex:
    """Find which stored page shows a given row."""

    def __init__(self, pages: Sequence[SourcePage]) -> None:
        self._lines: dict[tuple[str | None, str], int] = {}
        for page in pages:
            for line in page.text.split("\n"):
                self._lines.setdefault((page.sheet_name, line), page.page_no)

    def page_of(self, sheet: str, cells: list[str]) -> int | None:
        return self._lines.get((sheet, row_line(cells)))


def _type_value(name: str, found: Found) -> ResolvedField:
    resolved = ResolvedField(confidence=found.confidence, evidence=found.evidence, page=found.page)
    raw = found.raw
    flag = UNPARSEABLE
    if name in MONEY_FIELDS:
        resolved.value = parse_amount(raw)
    elif name == "invoice_date":
        resolved.value, ambiguous = parse_date(raw)
        flag = AMBIGUOUS_DATE if ambiguous else UNPARSEABLE
    elif name == "currency":
        code = raw.strip().upper()
        symbol_codes = CURRENCY_SYMBOLS.get(raw.strip(), frozenset())
        if len(symbol_codes) == 1:
            code = next(iter(symbol_codes))
        resolved.value = code if re.fullmatch(r"[A-Z]{3}", code) else None
    else:
        resolved.value = raw
    if resolved.value is None:
        return ResolvedField(
            evidence=found.evidence,
            page=found.page,
            note="The cell could not be read unambiguously.",
            flags=[flag],
            rejected_value=raw,
        )
    return resolved


def resolve_field(name: str, values: list[Found]) -> ResolvedField:
    """One value if every cell agrees; otherwise null and flagged as conflicting."""
    if not values:
        return ResolvedField()
    typed = [_type_value(name, found) for found in values]
    readable = [item for item in typed if item.value is not None]
    if not readable:
        return typed[0]
    distinct = {
        normalize_key(str(item.value)) if isinstance(item.value, str) else item.value
        for item in readable
    }
    if len(distinct) > 1:
        seen = " / ".join(dict.fromkeys(str(item.value) for item in readable))
        return ResolvedField(
            evidence=readable[0].evidence,
            page=readable[0].page,
            note=f"Cells disagree: {seen}"[:200],
            flags=[CONFLICTING],
        )
    return readable[0]


class SpreadsheetExtractor:
    def __init__(self, llm: InvoiceExtractor | None) -> None:
        self.llm = llm
        self.warnings: list[str] = []
        self.used_models: list[str] = []

    def extract(
        self, sheets: Sequence[Sheet], pages: Sequence[SourcePage]
    ) -> list[InvoiceResult] | None:
        """Return invoices, or None when the sheets do not look like tabular invoice data."""
        index = PageIndex(pages)
        drafts: dict[str, Draft] = {}
        shared = Draft()  # document-level values that name no invoice

        for sheet in sheets:
            preamble = self._pairs(sheet, sheet.preamble, index)
            pairs = self._key_value_sheet(sheet, index)
            if pairs is not None:
                preamble.absorb(pairs)
                table: dict[str, Draft] = {}
            else:
                table = self._table(sheet, index, preamble)
            number = preamble.values.get("invoice_number")
            if table:
                shared_target = table.get("") if len(table) == 1 else None
                (shared_target or shared).absorb(preamble)
            elif number:
                key = normalize_key(number[0].raw)
                drafts.setdefault(key, Draft(number[0].raw)).absorb(preamble)
            else:
                shared.absorb(preamble)
            for key, draft in table.items():
                drafts.setdefault(key, Draft(draft.number)).absorb(draft)

        drafts = self._attach_shared(drafts, shared)
        results = [
            self._result(number, draft, pages)
            for number, draft in enumerate(drafts.values(), start=1)
        ]
        useful = any(
            result.line_items
            or result.fields["invoice_number"].value
            or result.fields["total"].value is not None
            for result in results
        )
        return results if useful else None

    def _attach_shared(self, drafts: dict[str, Draft], shared: Draft) -> dict[str, Draft]:
        """Unnamed values belong to the only invoice; with several, they cannot be assigned."""
        unnamed = drafts.pop("", None)
        if unnamed:
            unnamed.absorb(shared)
            shared = unnamed
        if not shared.values and not shared.line_items:
            return drafts
        if not drafts:
            return {"": shared}
        if len(drafts) == 1:
            next(iter(drafts.values())).absorb(shared)
        elif shared.line_items:
            drafts[""] = shared
        else:
            self.warnings.append("unassigned_values: values outside the invoice rows were ignored")
        return drafts

    def _pairs(self, sheet: Sheet, rows: list[list[str]], index: PageIndex) -> Draft:
        """Read "label | value" and "label: value" rows."""
        draft = Draft()
        for row in rows:
            cells = [cell for cell in row if cell]
            if len(cells) == 1 and ":" in cells[0]:
                cells = [part.strip() for part in cells[0].split(":", 1)]
            if len(cells) < 2:
                continue
            name = match_header(cells[0])
            if name in DOCUMENT_LEVEL:
                page = index.page_of(sheet.name, row)
                draft.add(name, Found(cells[1], clip(row_line(row)), page))
                if page:
                    draft.pages.add(page)
        return draft

    def _key_value_sheet(self, sheet: Sheet, index: PageIndex) -> Draft | None:
        if len(sheet.headers) != 2:
            return None
        rows = ([sheet.raw_headers] if sheet.raw_headers else []) + sheet.rows
        labels = [match_header(row[0].rstrip(":")) for row in rows]
        known = sum(label in DOCUMENT_LEVEL for label in labels)
        first_title = clean_header(sheet.raw_headers[0]) if sheet.raw_headers else ""
        is_titled = first_title in KEY_VALUE_TITLES or match_header(first_title) is not None
        header_is_pair = bool(sheet.raw_headers) and match_header(sheet.raw_headers[1]) is None
        if known < 2 or not (is_titled and header_is_pair):
            return None
        return self._pairs(sheet, [[row[0].rstrip(":"), row[1]] for row in rows], index)

    def _map_columns(self, sheet: Sheet) -> tuple[dict[str, int], float]:
        matches: dict[str, list[int]] = {}
        for column, header in enumerate(sheet.headers):
            if name := match_header(header):
                matches.setdefault(name, []).append(column)
        clashes = any(len(columns) > 1 for columns in matches.values())
        too_few = len(sheet.headers) >= 3 and len(matches) < 2
        if (clashes or too_few) and self.llm and sheet.rows:
            return self._ask_llm(sheet), LLM_CONFIDENCE
        return {name: columns[0] for name, columns in matches.items()}, 1.0

    def _ask_llm(self, sheet: Sheet) -> dict[str, int]:
        user = HEADER_MAPPING_TEMPLATE.format(
            headers=json.dumps(sheet.headers, ensure_ascii=False),
            sample_rows=json.dumps(sheet.rows[:SAMPLE_ROWS], ensure_ascii=False),
        )
        answer = self.llm.request(
            HEADER_MAPPING_SYSTEM, user, HeaderMapping, self.used_models, MAPPING_OUTPUT_TOKENS
        )
        mapping: dict[str, int] = {}
        for header, name in answer.mapping.items():
            # Ignore invented headers and unknown field names.
            if header in sheet.headers and name in DOCUMENT_LEVEL | LINE_LEVEL:
                mapping.setdefault(name, sheet.headers.index(header))
        return mapping

    def _reinterpret(self, sheet: Sheet, columns: dict[str, int]) -> dict[str, int]:
        """Resolve "Total" and "Amount", which can mean a line or the whole invoice."""
        columns = dict(columns)
        number = columns.get("invoice_number")
        groups: dict[str, list[list[str]]] = {}
        for row in sheet.rows:
            groups.setdefault(row[number] if number is not None else "", []).append(row)
        has_lines = bool(columns.keys() & {"description", "quantity", "unit_price"})
        if "total" in columns and "amount" not in columns and has_lines:
            column = columns["total"]
            if any(len({row[column] for row in rows}) > 1 for rows in groups.values()):
                columns["amount"] = columns.pop("total")
        if (
            "amount" in columns
            and "total" not in columns
            and not has_lines
            and number is not None
            and all(len(rows) == 1 for rows in groups.values())
        ):
            columns["total"] = columns.pop("amount")  # a ledger: one row per invoice
        return columns

    def _table(self, sheet: Sheet, index: PageIndex, preamble: Draft) -> dict[str, Draft]:
        columns, confidence = self._map_columns(sheet)
        if not columns.keys() & (LINE_LEVEL | {"invoice_number", "total"}):
            return {}
        columns = self._reinterpret(sheet, columns)
        drafts: dict[str, Draft] = {}
        current = ""
        for row in sheet.rows:
            cell = {name: row[column] for name, column in columns.items()}
            if number := cell.get("invoice_number"):
                current = normalize_key(number)
            elif any(cell.get(name) for name in DOCUMENT_LEVEL - set(MONEY_FIELDS)):
                current = ""  # a new row with its own details but no number
            draft = drafts.setdefault(current, Draft(cell.get("invoice_number") or None))
            page = index.page_of(sheet.name, row)
            if page:
                draft.pages.add(page)
            evidence = clip(row_line(row))
            if self._totals_row(row, cell, draft, evidence, page, confidence):
                continue
            for name in DOCUMENT_LEVEL & cell.keys():
                draft.add(name, Found(cell[name], evidence, page, confidence))
            if item := self._line_item(cell, evidence, page, confidence):
                draft.line_items.append(item)
        if len(drafts) == 1 and "" in drafts and (number := preamble.values.get("invoice_number")):
            drafts[""].number = number[0].raw
        return {key: draft for key, draft in drafts.items() if draft.values or draft.line_items}

    def _totals_row(self, row, cell, draft, evidence, page, confidence) -> bool:
        """A "Subtotal / Tax / Total" row inside a line-item table is not a line item."""
        labels = [text for text in row if text and parse_amount(text) is None]
        if len(labels) != 1:
            return False
        name = match_header(labels[0].rstrip(":"))
        if name not in MONEY_FIELDS or cell.get("quantity"):
            return False
        numbers = [text for text in row if parse_amount(text) is not None]
        if not numbers:
            return False
        draft.add(name, Found(cell.get("amount") or numbers[-1], evidence, page, confidence))
        return True

    def _line_item(self, cell, evidence, page, confidence) -> LineItemResult | None:
        if not any(cell.get(name) for name in LINE_LEVEL):
            return None
        item = LineItemResult(
            description=cell.get("description") or None,
            confidence=confidence,
            evidence=evidence,
            page=page,
        )
        for name in LINE_NUMBER_FIELDS:
            if raw := cell.get(name):
                value = parse_amount(raw)
                if value is None:
                    item.flags[name] = [UNPARSEABLE]
                else:
                    setattr(item, name, value)
        return None if item.is_empty else item

    def _result(self, number: int, draft: Draft, pages: Sequence[SourcePage]) -> InvoiceResult:
        fields = empty_fields()
        for name in FIELD_NAMES:
            fields[name] = resolve_field(name, draft.values.get(name, []))
        if fields["invoice_number"].value is None and draft.number:
            first = draft.values.get("invoice_number", [])
            if not first:
                fields["invoice_number"] = ResolvedField(draft.number, 1.0, draft.number)
        used = draft.pages or {page.page_no for page in pages}
        return InvoiceResult(
            invoice_index=number,
            page_start=min(used),
            page_end=max(used),
            fields=fields,
            line_items=draft.line_items,
            credit_note=any(CREDIT_NOTE.search(page.text) for page in pages),
            model=",".join(dict.fromkeys(self.used_models)) or "rules",
        )
