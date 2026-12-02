"""Extract one invoice from its pages: request, validate, repair, chunk, merge, verify."""

import json
import re
from collections.abc import Sequence
from dataclasses import replace
from decimal import Decimal
from pathlib import PurePosixPath
from typing import TypeVar

from pydantic import BaseModel, ValidationError

from app.core.config import Settings
from app.core.errors import ProcessingError, ReasonCode
from app.extraction import prompts
from app.extraction.evidence import verify_field, verify_line_item
from app.extraction.llm import ChatClient, OutputTruncatedError, RequestTooLargeError
from app.extraction.merge import merge_field, merge_line_items
from app.extraction.schema import (
    FullPass,
    HeaderPass,
    LineItemsPass,
    LLMField,
    LLMLineItem,
    TotalsPass,
)
from app.extraction.segment import Segment
from app.extraction.types import (
    CONFLICTING,
    FIELD_NAMES,
    InvoiceResult,
    SourcePage,
)

# Room for the answer: a fixed part for the header fields and the model's reasoning, plus a
# part that grows with the item table. A lower figure leaves more of the per-minute quota.
BASE_OUTPUT_TOKENS = 1000
OUTPUT_TOKENS_PER_CHAR = 1.2
MIN_SPLIT_LINES = 8
PREVIOUS_OUTPUT_CHARS = 6000
CREDIT_NOTE = re.compile(r"\bcredit\s+(?:note|memo)\b", re.IGNORECASE)

Model = TypeVar("Model", bound=BaseModel)


def parse_output(content: str, model: type[Model]) -> Model:
    """Validate raw model text against the schema. Decimals are kept exact."""
    data = json.loads(content, parse_float=Decimal)
    return model.model_validate(data)


def _error_summary(error: Exception) -> str:
    if isinstance(error, ValidationError):
        return "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in error.errors()[:8])
    return str(error)[:300]


def split_page(page: SourcePage, limit: int) -> list[SourcePage]:
    """Cut an oversize page between lines; every piece keeps the page number."""
    pieces: list[str] = []
    lines: list[str] = []
    size = 0
    for line in page.text.splitlines():
        for start in range(0, max(len(line), 1), limit):
            part = line[start : start + limit]
            if lines and size + len(part) > limit:
                pieces.append("\n".join(lines))
                lines, size = [], 0
            lines.append(part)
            size += len(part) + 1
    if lines:
        pieces.append("\n".join(lines))
    return [replace(page, text=text) for text in pieces] or [page]


def chunk_pages(pages: Sequence[SourcePage], limit: int, max_pages: int) -> list[list[SourcePage]]:
    chunks: list[list[SourcePage]] = []
    size = 0
    pieces = (piece for page in pages for piece in split_page(page, limit))
    for piece in pieces:
        if not chunks or size + len(piece.text) > limit or len(chunks[-1]) >= max_pages:
            chunks.append([])
            size = 0
        chunks[-1].append(piece)
        size += len(piece.text)
    return chunks


class InvoiceExtractor:
    def __init__(self, client: ChatClient, settings: Settings) -> None:
        self.client = client
        self.settings = settings

    def _prompt(self, kind: str, pages: Sequence[SourcePage], filename: str) -> str:
        text = "\n".join(f"[Page {page.page_no}]\n{page.text}" for page in pages)
        confidences = [p.ocr_confidence for p in pages if p.ocr_confidence is not None]
        # The real filename is user input and may hold personal data: send only the type.
        extension = PurePosixPath(filename).suffix.lower()
        return prompts.extraction_prompt(
            kind,
            filename=f"document{extension}",
            source_type=pages[0].method if pages[0].method != "sheet" else "spreadsheet",
            page_range=f"{pages[0].page_no}-{pages[-1].page_no}",
            ocr=f"{sum(confidences) / len(confidences):.0f}" if confidences else "NA",
            text=text,
        )

    def request(
        self,
        system: str,
        user: str,
        model: type[Model],
        used_models: list[str],
        max_tokens: int,
    ) -> Model:
        """One call with a single repair attempt for invalid output."""
        ceiling = self.settings.llm_max_output_tokens
        try:
            completion = self.client.complete(system, user, max_tokens)
        except OutputTruncatedError:
            if max_tokens >= ceiling:
                raise
            completion = self.client.complete(system, user, ceiling)
        try:
            parsed = parse_output(completion.content, model)
        except (json.JSONDecodeError, ValidationError) as error:
            repair = prompts.REPAIR_TEMPLATE.format(
                parser_error=_error_summary(error),
                previous_output=completion.content[:PREVIOUS_OUTPUT_CHARS],
            )
            try:
                completion = self.client.complete(system, repair, ceiling)
                parsed = parse_output(completion.content, model)
            except (json.JSONDecodeError, ValidationError, OutputTruncatedError) as final:
                raise ProcessingError(
                    ReasonCode.LLM_INVALID_JSON,
                    "The language model did not return valid data, even after a repair attempt.",
                ) from final
            # Cache under the original request so a rerun does not repeat the bad answer.
            completion = replace(completion, cache_key=self.client.cache_key(system, user))
        self.client.remember(completion)
        used_models.append(completion.model)
        return parsed

    def _pass(
        self,
        kind: str,
        schema: type[Model],
        pages: Sequence[SourcePage],
        filename: str,
        used: list[str],
    ) -> Model:
        user = self._prompt(kind, pages, filename)
        characters = sum(len(page.text) for page in pages)
        budget = min(
            BASE_OUTPUT_TOKENS + int(OUTPUT_TOKENS_PER_CHAR * characters),
            self.settings.llm_max_output_tokens,
        )
        return self.request(prompts.SYSTEM_PROMPT, user, schema, used, budget)

    def _line_items(
        self, pages: list[SourcePage], filename: str, used: list[str]
    ) -> list[LLMLineItem]:
        """Line items for one chunk, halving it if the answer does not fit."""
        try:
            return self._pass("line_items", LineItemsPass, pages, filename, used).line_items
        except (OutputTruncatedError, RequestTooLargeError) as exc:
            lines = sum(len(page.text.splitlines()) for page in pages)
            if len(pages) > 1:
                middle = len(pages) // 2
                halves = [pages[:middle], pages[middle:]]
            elif lines >= MIN_SPLIT_LINES:
                limit = max(len(pages[0].text) // 2, 1)
                halves = [[piece] for piece in split_page(pages[0], limit)]
            else:
                raise ProcessingError(
                    ReasonCode.LLM_INVALID_JSON,
                    "A section of the invoice was too large for the language model.",
                ) from exc
            return [item for half in halves for item in self._line_items(half, filename, used)]

    def _chunked(
        self, pages: Sequence[SourcePage], filename: str, used: list[str]
    ) -> tuple[FullPass, list[str]]:
        limit = self.settings.llm_max_input_chars
        pieces = [piece for page in pages for piece in split_page(page, limit)]
        head = chunk_pages(pieces[: self.settings.header_pages], limit, len(pieces))[0]
        tail: list[SourcePage] = []
        for piece in reversed(pieces[-self.settings.totals_pages :]):
            if tail and len(piece.text) + sum(len(p.text) for p in tail) > limit:
                break
            tail.insert(0, piece)

        header = self._pass("header", HeaderPass, head, filename, used)
        totals = self._pass("totals", TotalsPass, tail, filename, used)
        currency, conflicted = merge_field(header.currency, totals.currency)
        items = merge_line_items(
            self._line_items(chunk, filename, used)
            for chunk in chunk_pages(pages, limit, self.settings.full_pass_max_pages)
        )
        merged = FullPass(
            document_is_invoice=header.document_is_invoice,
            multiple_invoices_detected=header.multiple_invoices_detected,
            invoice_number=header.invoice_number,
            invoice_date=header.invoice_date,
            supplier_name=header.supplier_name,
            customer_name=header.customer_name,
            subtotal=totals.subtotal,
            tax=totals.tax,
            total=totals.total,
            currency=currency,
            line_items=items,
        )
        return merged, ["currency"] if conflicted else []

    def extract(self, segment: Segment, filename: str) -> InvoiceResult:
        pages = segment.pages
        used: list[str] = []
        conflicts: list[str] = []
        size = sum(len(page.text) for page in pages)
        output: FullPass | None = None
        if (
            len(pages) <= self.settings.full_pass_max_pages
            and size <= self.settings.llm_max_input_chars
        ):
            try:
                output = self._pass("full", FullPass, pages, filename, used)
            except (OutputTruncatedError, RequestTooLargeError):
                output = None  # too much for one request: fall back to passes
        if output is None:
            try:
                output, conflicts = self._chunked(pages, filename, used)
            except (OutputTruncatedError, RequestTooLargeError) as exc:
                raise ProcessingError(
                    ReasonCode.LLM_INVALID_JSON,
                    "The invoice was too large for the language model to answer.",
                ) from exc
        return self._resolve(segment, output, conflicts, used)

    def _resolve(
        self, segment: Segment, output: FullPass, conflicts: list[str], used: list[str]
    ) -> InvoiceResult:
        """Check every value against the source text before accepting it."""
        pages = segment.pages
        fields = {}
        for name in FIELD_NAMES:
            raw: LLMField = getattr(output, name)
            fields[name] = verify_field(name, raw, pages)
            if name in conflicts:
                fields[name].flags.append(CONFLICTING)
        items = [verify_line_item(item, pages) for item in output.line_items]
        return InvoiceResult(
            invoice_index=segment.index,
            page_start=pages[0].page_no,
            page_end=pages[-1].page_no,
            fields=fields,
            line_items=[item for item in items if not item.is_empty],
            is_invoice=output.document_is_invoice,
            multiple_invoices=output.multiple_invoices_detected,
            credit_note=any(CREDIT_NOTE.search(page.text) for page in pages),
            raw=json.loads(output.model_dump_json()),
            model=",".join(dict.fromkeys(used)),
        )
