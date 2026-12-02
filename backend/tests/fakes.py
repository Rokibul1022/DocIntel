"""Deterministic stand-ins for the language model and the embedding model."""

import hashlib
import json
import math
import re
from collections.abc import Callable

from app.extraction.llm import Completion

EMPTY = {"value": None, "confidence": 0.0, "evidence": None, "page": None, "note": None}
DOCUMENT = re.compile(r"<document_text>\n(.*?)\n</document_text>", re.DOTALL)
PATTERNS = {
    "invoice_number": r"Invoice Number:\s*(\S+)",
    "invoice_date": r"Invoice Date:\s*(\S+)",
    "supplier_name": r"^(.*(?:LTD|Ltd|Inc|GmbH))\b",
    "customer_name": r"Bill To:\s*(.+?)\s*$",
    "subtotal": r"Subtotal:\s*([\d.]+)",
    "tax": r"Tax:\s*([\d.]+)",
    "total": r"^\s*Total:\s*([\d.]+)",
    "currency": r"\b(USD|EUR|GBP|BDT)\b",
}
LINE_ITEM = re.compile(
    r"^\s*(Widget \w+|Service \w+)\s+(\d+)\s+([\d.]+)\s+([\d.]+)\s*$", re.MULTILINE
)


def field(value, evidence: str | None = None, confidence: float = 0.95) -> dict:
    if value is None:
        return dict(EMPTY)
    return {
        "value": value,
        "confidence": confidence,
        "evidence": evidence if evidence is not None else str(value),
        "page": 1,
        "note": None,
    }


def cell(value) -> dict:
    return {"value": value, "evidence": None if value is None else str(value)}


def line_item(description, quantity, unit_price, amount) -> dict:
    return {
        "description": cell(description),
        "quantity": cell(quantity),
        "unit_price": cell(unit_price),
        "amount": cell(amount),
        "confidence": 0.9,
    }


def invoice_answer(**overrides) -> dict:
    """The correct answer for the standard fixture invoice, with optional replacements."""
    answer = {
        "document_is_invoice": True,
        "multiple_invoices_detected": False,
        "invoice_number": field("INV-2041", "Invoice Number: INV-2041"),
        "invoice_date": field("2026-03-14", "Invoice Date: 2026-03-14"),
        "supplier_name": field("ACME SUPPLIES LTD"),
        "customer_name": field("Northwind Traders", "Bill To: Northwind Traders"),
        "subtotal": field(181.00, "Subtotal: 181.00"),
        "tax": field(18.10, "Tax: 18.10"),
        "total": field(199.10, "Total: 199.10 USD"),
        "currency": field("USD", "Total: 199.10 USD"),
        "line_items": [
            line_item("Widget A", 4, 25.00, 100.00),
            line_item("Widget B", 2, 40.50, 81.00),
        ],
    }
    answer.update(overrides)
    return answer


def read_answer(user_prompt: str) -> str:
    """Answer an extraction prompt by pattern-matching the document text it contains."""
    match = DOCUMENT.search(user_prompt)
    text = match.group(1) if match else ""
    values = {}
    for name, pattern in PATTERNS.items():
        found = re.search(pattern, text, re.MULTILINE)
        values[name] = field(found.group(1), found.group(0).strip()) if found else dict(EMPTY)
    items = [line_item(*row) for row in LINE_ITEM.findall(text)]
    return json.dumps(
        {
            "document_is_invoice": bool(re.search(r"invoice", text, re.IGNORECASE)),
            "multiple_invoices_detected": False,
            **values,
            "line_items": items,
        }
    )


class FakeClient:
    """Implements the LLMClient interface used by the extractor.

    `answers` are returned (or raised) in order; afterwards `responder` handles requests.
    """

    def __init__(
        self, answers: list | None = None, responder: Callable[[str], str] = read_answer
    ) -> None:
        self.answers = list(answers or [])
        self.responder = responder
        self.requests: list[tuple[str, str, int]] = []
        self.remembered: list[Completion] = []

    def cache_key(self, system: str, user: str) -> str:
        return hashlib.sha256((system + user).encode()).hexdigest()

    def complete(self, system: str, user: str, max_tokens: int) -> Completion:
        self.requests.append((system, user, max_tokens))
        answer = self.answers.pop(0) if self.answers else self.responder(user)
        if isinstance(answer, BaseException) or (
            isinstance(answer, type) and issubclass(answer, BaseException)
        ):
            raise answer
        if isinstance(answer, dict):
            answer = json.dumps(answer)
        return Completion(answer, "fake-model", self.cache_key(system, user))

    def remember(self, completion: Completion) -> None:
        self.remembered.append(completion)


class FakeEmbedder:
    """Hashed bag of words: texts sharing words are close together."""

    def encode(self, texts):
        return [self._vector(text) for text in texts]

    def _vector(self, text: str) -> list[float]:
        vector = [0.0] * 384
        for word in re.findall(r"\w+", text.lower()):
            vector[int(hashlib.md5(word.encode()).hexdigest(), 16) % 384] += 1.0
        norm = math.sqrt(sum(v * v for v in vector)) or 1.0
        return [v / norm for v in vector]
