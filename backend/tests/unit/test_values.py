from datetime import date
from decimal import Decimal

import pytest

from app.extraction.values import (
    ISO_4217,
    contains_number,
    currency_in_text,
    find_dates,
    normalize_key,
    parse_amount,
    parse_date,
)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("1234.50", "1234.50"),
        ("$1,234.50", "1234.50"),
        ("1.234,50", "1234.50"),
        ("1 234,50", "1234.50"),
        ("12,50", "12.50"),
        ("12,345,678", "12345678"),
        ("1,234", "1234"),
        ("(40.00)", "-40.00"),
        ("-$3.00", "-3.00"),
        ("$-3.00", "-3.00"),
        ("40.00-", "-40.00"),
        ("€5", "5"),
        ("Tk. 500", "500"),
        ("USD 199.10", "199.10"),
        ("199.10 USD", "199.10"),
    ],
)
def test_parse_amount(text, expected):
    assert parse_amount(text) == Decimal(expected)


@pytest.mark.parametrize("text", ["", "abc", "1.2.3", "12-14", "INV-2041", "1,23,4", "N/A"])
def test_parse_amount_rejects_unclear_text(text):
    assert parse_amount(text) is None


@pytest.mark.parametrize(
    ("source", "value", "found"),
    [
        ("Total: 199.10 USD", "199.1", True),
        ("Total: 1,990.00", "1990", True),
        ("Summe 1.990,00", "1990.00", True),
        ("Total 1 990,00", "1990", True),
        ("Total: 199.10", "199.01", False),
        ("Invoice INV-2041", "2041", True),
        ("Order 12041", "2041", False),
        ("Balance (50.00)", "-50", True),
        ("Credit -50.00", "-50", True),
        ("Total 50.00", "-50", False),  # the sign must be written
    ],
)
def test_contains_number(source, value, found):
    assert contains_number(source, Decimal(value)) is found


@pytest.mark.parametrize(
    "text",
    [
        "2026-03-14",
        "2026/03/14",
        "14/03/2026",
        "03/14/2026",
        "14.03.2026",
        "14-03-26",
        "14 March 2026",
        "14th Mar, 2026",
        "14-Mar-2026",
        "March 14, 2026",
        "Mar 14 2026",
    ],
)
def test_date_formats(text):
    assert parse_date(text) == (date(2026, 3, 14), False)


def test_ambiguous_numeric_date_is_not_guessed():
    assert parse_date("03/04/2026") == (None, True)
    assert {m.value for m in find_dates("03/04/2026")} == {date(2026, 4, 3), date(2026, 3, 4)}


def test_same_day_and_month_is_not_ambiguous():
    assert parse_date("04/04/2026") == (date(2026, 4, 4), False)


@pytest.mark.parametrize("text", ["2026-13-40", "yesterday", "31/02/2026", "v1.2.3"])
def test_invalid_dates(text):
    assert parse_date(text)[0] is None


@pytest.mark.parametrize(
    ("code", "text", "found"),
    [
        ("USD", "199.10 USD", True),
        ("USD", "$199.10", True),
        ("AUD", "$199.10", True),
        ("EUR", "€ 10", True),
        ("BDT", "Tk. 500", True),
        ("BDT", "৳500", True),
        ("USD", "10 euros", False),
        ("EUR", "Country: Germany", False),
        ("ALL", "pay all of it", False),
    ],
)
def test_currency_in_text(code, text, found):
    assert currency_in_text(code, text) is found


def test_iso_codes_and_keys():
    assert {"USD", "EUR", "GBP", "BDT"} <= ISO_4217
    assert "XXX" not in ISO_4217
    assert normalize_key("INV-2041 / a") == "inv2041a"
    assert normalize_key(None) == ""
