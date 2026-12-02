"""Parse and locate numbers, dates and currencies as documents write them. Pure functions."""

import re
import unicodedata
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation

ISO_4217 = frozenset(
    """
    AED AFN ALL AMD ANG AOA ARS AUD AWG AZN BAM BBD BDT BGN BHD BIF BMD BND BOB BRL BSD BTN
    BWP BYN BZD CAD CDF CHF CLP CNY COP CRC CUP CVE CZK DJF DKK DOP DZD EGP ERN ETB EUR FJD
    FKP GBP GEL GHS GIP GMD GNF GTQ GYD HKD HNL HTG HUF IDR ILS INR IQD IRR ISK JMD JOD JPY
    KES KGS KHR KMF KPW KRW KWD KYD KZT LAK LBP LKR LRD LSL LYD MAD MDL MGA MKD MMK MNT MOP
    MRU MUR MVR MWK MXN MYR MZN NAD NGN NIO NOK NPR NZD OMR PAB PEN PGK PHP PKR PLN PYG QAR
    RON RSD RUB RWF SAR SBD SCR SDG SEK SGD SHP SLE SOS SRD SSP STN SVC SYP SZL THB TJS TMT
    TND TOP TRY TTD TWD TZS UAH UGX USD UYU UZS VED VES VND VUV WST XAF XCD XOF XPF YER ZAR
    ZMW ZWG
    """.split()  # noqa: SIM905 - far more readable than a list of 170 strings
)

DOLLAR_CODES = frozenset({"USD", "AUD", "CAD", "SGD", "HKD", "NZD"})
CURRENCY_SYMBOLS: dict[str, frozenset[str]] = {
    "$": DOLLAR_CODES,
    "€": frozenset({"EUR"}),
    "£": frozenset({"GBP"}),
    "৳": frozenset({"BDT"}),
    "₹": frozenset({"INR"}),
    "¥": frozenset({"JPY", "CNY"}),
}
TAKA_WORD = re.compile(r"\bTk\.?(?=\s*\d)")

MONTHS = {
    name: number
    for number, names in enumerate(
        [
            ("jan", "january"),
            ("feb", "february"),
            ("mar", "march"),
            ("apr", "april"),
            ("may",),
            ("jun", "june"),
            ("jul", "july"),
            ("aug", "august"),
            ("sep", "sept", "september"),
            ("oct", "october"),
            ("nov", "november"),
            ("dec", "december"),
        ],
        start=1,
    )
    for name in names
}

ISO_DATE = re.compile(r"(?<!\d)(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})(?!\d)")
NUMERIC_DATE = re.compile(r"(?<![\d.])(\d{1,2})([-/.])(\d{1,2})\2(\d{4}|\d{2})(?!\d)")
DAY_MONTH = re.compile(
    r"(?<!\d)(\d{1,2})(?:st|nd|rd|th)?[\s\-/.]*([A-Za-z]{3,9})\.?[\s\-/.,]*(\d{4}|\d{2})(?!\d)"
)
MONTH_DAY = re.compile(r"\b([A-Za-z]{3,9})\.?\s+(\d{1,2})(?:st|nd|rd|th)?\s*,?\s+(\d{4})(?!\d)")

PLAIN_NUMBER = re.compile(r"(?<![\d.,])\d+(?:[.,'’]\d+)*(?!\d)")
SPACED_NUMBER = re.compile(r"(?<![\d.,])\d{1,3}(?:[ \u00a0]\d{3})+(?:[.,]\d+)?(?!\d)")
AMOUNT_BODY = re.compile(r"^(?:\d[\d.,'’ \u00a0]*|\.\d+)$")
CURRENCY_PREFIX = re.compile(r"^(?:([A-Z]{3})\b|Tk\.?|[$€£৳₹¥])\s*")
CURRENCY_SUFFIX = re.compile(r"\s*(?:\b([A-Z]{3})|Tk\.?|[$€£৳₹¥])$")


def normalize_text(text: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


def normalize_key(text: str | None) -> str:
    """Letters and digits only, for comparing invoice numbers and names."""
    return "".join(ch for ch in (text or "").casefold() if ch.isalnum())


def _grouped(body: str, thousands: str, decimal: str) -> Decimal | None:
    """Parse `body` assuming the given separators; None if the grouping is impossible."""
    whole, separator, fraction = body.rpartition(decimal) if decimal in body else (body, "", "")
    if separator and (decimal in whole or thousands in fraction):
        return None
    groups = whole.split(thousands)
    if len(groups) > 1 and (
        not 1 <= len(groups[0]) <= 3 or any(len(group) != 3 for group in groups[1:])
    ):
        return None
    try:
        return Decimal("".join(groups) + (f".{fraction}" if separator else ""))
    except InvalidOperation:
        return None


def number_candidates(token: str) -> set[Decimal]:
    """Every value a written number could mean ("1,234" or "1.234" can be read two ways)."""
    body = re.sub(r"['’ \u00a0]", "", token)
    readings = (_grouped(body, ",", "."), _grouped(body, ".", ","))
    return {value for value in readings if value is not None}


def _strip_currency(value: str) -> str:
    """Remove one currency symbol or ISO code from each end ("INV" is not a currency)."""
    for pattern in (CURRENCY_PREFIX, CURRENCY_SUFFIX):
        match = pattern.search(value)
        if match and (match.group(1) is None or match.group(1) in ISO_4217):
            value = (value[: match.start()] + value[match.end() :]).strip()
    return value


def parse_amount(text: str) -> Decimal | None:
    """Read one amount such as "$1,234.50", "12,50" or "(40.00)". None if not clearly one."""
    value = text.strip()
    negative = value.startswith("(") and value.endswith(")")
    if negative:
        value = value[1:-1].strip()
    for _ in range(2):  # a symbol may come before or after the sign
        if value and value[0] in "+-":
            negative = negative or value[0] == "-"
            value = value[1:].strip()
        value = _strip_currency(value)
    if value.endswith("-"):
        negative, value = True, value[:-1].strip()
    if not AMOUNT_BODY.match(value):
        return None
    body = re.sub(r"['’ \u00a0]", "", value)
    commas, dots = body.count(","), body.count(".")
    if commas and dots:
        decimal = "," if body.rfind(",") > body.rfind(".") else "."
    elif commas:
        # A single comma followed by one or two digits is a decimal comma.
        decimal = "," if commas == 1 and len(body.rsplit(",", 1)[1]) != 3 else "."
    else:
        decimal = "." if dots == 1 else ","
    thousands = "." if decimal == "," else ","
    number = _grouped(body, thousands, decimal)
    if number is None:
        return None
    return -number if negative else number


def find_numbers(text: str) -> list[tuple[Decimal, bool]]:
    """All numbers in the text as (value, written-as-negative) pairs."""
    found: list[tuple[Decimal, bool]] = []
    for pattern in (PLAIN_NUMBER, SPACED_NUMBER):
        for match in pattern.finditer(text):
            before = text[max(0, match.start() - 4) : match.start()].rstrip(" $€£৳₹¥")
            negative = before.endswith(("-", "(", "−"))
            found += [(value, negative) for value in number_candidates(match.group())]
    return found


def contains_number(text: str, value: Decimal) -> bool:
    return any(
        number == abs(value) and (value >= 0 or negative) for number, negative in find_numbers(text)
    )


@dataclass(frozen=True)
class DateMatch:
    value: date
    ambiguous: bool = False  # day and month could be swapped


def _make_date(year: int, month: int, day: int) -> date | None:
    if year < 100:
        year += 2000
    try:
        return date(year, month, day)
    except ValueError:
        return None


def find_dates(text: str) -> list[DateMatch]:
    matches: list[DateMatch] = []

    def add(value: date | None, ambiguous: bool = False) -> None:
        if value:
            matches.append(DateMatch(value, ambiguous))

    for year, month, day in ISO_DATE.findall(text):
        add(_make_date(int(year), int(month), int(day)))
    for first, _, second, year in NUMERIC_DATE.findall(text):
        a, b, y = int(first), int(second), int(year)
        day_first, month_first = _make_date(y, b, a), _make_date(y, a, b)
        ambiguous = bool(day_first and month_first and day_first != month_first)
        add(day_first, ambiguous)
        if month_first != day_first:
            add(month_first, ambiguous)
    for day, name, year in DAY_MONTH.findall(text):
        if name.lower() in MONTHS:
            add(_make_date(int(year), MONTHS[name.lower()], int(day)))
    for name, day, year in MONTH_DAY.findall(text):
        if name.lower() in MONTHS:
            add(_make_date(int(year), MONTHS[name.lower()], int(day)))
    return matches


def parse_date(text: str) -> tuple[date | None, bool]:
    """Read a single date value. Returns (None, True) when day and month are unclear."""
    value = re.sub(r"[ T]\d{1,2}:\d{2}(:\d{2})?$", "", text.strip())
    matches = find_dates(value)
    if not matches:
        return None, False
    if any(match.ambiguous for match in matches):
        return None, True
    return matches[0].value, False


def currency_in_text(code: str, text: str) -> bool:
    """True when the code itself, or a symbol that can mean it, appears in the text."""
    if re.search(rf"(?<![A-Za-z]){re.escape(code)}(?![A-Za-z])", text):
        return True
    if code == "BDT" and TAKA_WORD.search(text):
        return True
    return any(code in codes and symbol in text for symbol, codes in CURRENCY_SYMBOLS.items())
