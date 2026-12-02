import pytest

from app.extraction.segment import invoice_number_on, segment_pages
from app.extraction.types import SourcePage


def pages(*texts: str) -> list[SourcePage]:
    return [SourcePage(number, text) for number, text in enumerate(texts, start=1)]


def spans(segments) -> list[list[int]]:
    return [[page.page_no for page in segment.pages] for segment in segments]


@pytest.mark.parametrize(
    ("text", "number"),
    [
        ("Invoice Number: INV-001", "inv001"),
        ("INVOICE NO. 2026/55", "202655"),
        ("Invoice # A-9", "a9"),
        ("Invoice: INV-7", "inv7"),
        ("Bill No\nB1234", "b1234"),
        ("Invoice Date: 2026-01-01", None),
        ("Please quote your invoice number when paying", None),
        ("Original invoice no: INV-5", None),
        ("Ref invoice no INV-5\nInvoice No: CN-1", "cn1"),
        ("Invoice total: 500", None),
    ],
)
def test_invoice_number_on(text, number):
    assert invoice_number_on(text) == number


def test_one_invoice_per_page():
    result = segment_pages(pages("Invoice No: A1", "Invoice No: A2", "Invoice No: A3"))

    assert spans(result) == [[1], [2], [3]]
    assert [segment.index for segment in result] == [1, 2, 3]


def test_continuation_pages_stay_with_their_invoice():
    result = segment_pages(
        pages("Invoice No: A1", "more items", "Invoice No: A1", "Invoice No: B2", "totals")
    )
    assert spans(result) == [[1, 2, 3], [4, 5]]


def test_cover_page_joins_the_first_invoice():
    result = segment_pages(pages("Monthly pack", "Invoice No: A1", "Invoice No: A2"))
    assert spans(result) == [[1, 2], [3]]


def test_page_one_of_starts_a_new_invoice_without_a_number():
    result = segment_pages(
        pages("Invoice No: A1 Page 1 of 2", "Page 2 of 2", "TAX INVOICE Page 1 of 1")
    )
    assert spans(result) == [[1, 2], [3]]


def test_document_without_numbers_is_one_invoice():
    assert spans(segment_pages(pages("a", "b", "c"))) == [[1, 2, 3]]


def test_no_pages():
    assert segment_pages([]) == []


def test_thousand_pages_split_into_invoices():
    texts = [f"Invoice No: INV-{n // 2:04d}" if n % 2 == 0 else "continued" for n in range(1000)]
    result = segment_pages(pages(*texts))

    assert len(result) == 500
    assert all(len(segment.pages) == 2 for segment in result)
