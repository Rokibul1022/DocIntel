"""Opt-in checks against the real Groq API: pytest -m live"""

import os

import pytest

from app.core.config import Settings
from app.extraction.extract import InvoiceExtractor
from app.extraction.llm import LLMClient
from app.extraction.segment import Segment
from app.extraction.types import SourcePage
from tests.fixtures.make_fixtures import INVOICE_LINES

pytestmark = pytest.mark.live


@pytest.fixture
def live_settings(request):
    if "live" not in (request.config.option.markexpr or ""):
        pytest.skip("Run with -m live to call the real API.")
    if not os.environ.get("GROQ_API_KEY"):
        pytest.skip("GROQ_API_KEY is not set.")
    return Settings(_env_file=None)


def test_real_extraction(live_settings):
    extractor = InvoiceExtractor(LLMClient(live_settings), live_settings)
    pages = [SourcePage(1, "\n".join(INVOICE_LINES))]

    result = extractor.extract(Segment(1, pages), "invoice.pdf")

    values = {name: str(field.value) for name, field in result.fields.items()}
    print(values, result.model)
    assert values["invoice_number"] == "INV-2041"
    assert values["total"] in {"199.10", "199.1"}
    assert values["currency"] == "USD"
    assert len(result.line_items) == 2
