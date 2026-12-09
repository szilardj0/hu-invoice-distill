"""Parse Hungarian number, date and currency formats; put identifiers in canonical form.

Parsers raise ValueError on input they can't read; callers decide what a failure means.
"""

import re
import unicodedata
from datetime import date
from decimal import Decimal

from hu_invoice.schema import Currency

# ---------------------------------------------------------------- numbers

_SPACES = " \u00a0\u202f\u2009"  # space, no-break space, narrow no-break space, thin space
_INT_SPACE = rf"[0-9]{{1,3}}(?:[{_SPACES}][0-9]{{3}})+"
_INT_DOT = r"[0-9]{1,3}(?:\.[0-9]{3})+"
_INT_COMMA = r"[0-9]{1,3}(?:,[0-9]{3})+"
_INT_PLAIN = r"[0-9]+"

# Tried in order. Hungarian uses a decimal comma, so a lone comma is always decimal and a
# dot-grouped integer ("1.234") is read as thousands. A lone dot not followed by exactly three
# digits is a decimal point (machine exports); both separators means the last one is decimal.
_NUMBER_PATTERNS = [
    re.compile(rf"({_INT_SPACE})(?:[,.]([0-9]+))?"),
    re.compile(rf"({_INT_DOT})(?:,([0-9]+))?"),
    re.compile(rf"({_INT_COMMA})\.([0-9]+)"),
    re.compile(rf"({_INT_PLAIN})(?:,([0-9]+))?"),
    re.compile(rf"({_INT_PLAIN})\.([0-9]+)"),
]

# dot_decimal=True: "." is always the decimal point and "," only ever groups thousands.
_DOT_DECIMAL_PATTERNS = [
    re.compile(rf"({_INT_SPACE})(?:\.([0-9]+))?"),
    re.compile(rf"({_INT_COMMA})(?:\.([0-9]+))?"),
    re.compile(rf"({_INT_PLAIN})(?:\.([0-9]+))?"),
]


def parse_hu_number(text: str, *, dot_decimal: bool = False) -> Decimal:
    """Parse "1 234 567,50", "1.234.567,50", "1234567,5" and similar into an exact Decimal.

    The written precision is kept: "1 234,50" gives Decimal("1234.50").
    By default Hungarian conventions apply, so "2.500" is 2500. Pass dot_decimal=True for
    text known to use a decimal point (e.g. machine exports), where "2.500" is 2.5.
    """
    s = text.strip().replace("\u2212", "-")
    sign = ""
    if s and s[0] in "+-":
        sign, s = ("-" if s[0] == "-" else ""), s[1:]
    for pattern in _DOT_DECIMAL_PATTERNS if dot_decimal else _NUMBER_PATTERNS:
        m = pattern.fullmatch(s)
        if m is not None:
            integer = re.sub(rf"[{_SPACES}.,]", "", m.group(1))
            fraction = m.group(2)
            return Decimal(f"{sign}{integer}.{fraction}" if fraction else f"{sign}{integer}")
    raise ValueError(f"Not a Hungarian number: {text!r}")


# ---------------------------------------------------------------- dates

_MONTHS = {
    name: i + 1
    for i, names in enumerate(
        [
            ("januar", "jan"),
            ("februar", "febr", "feb"),
            ("marcius", "marc"),
            ("aprilis", "apr"),
            ("majus", "maj"),
            ("junius", "jun"),
            ("julius", "jul"),
            ("augusztus", "aug"),
            ("szeptember", "szept", "szep"),
            ("oktober", "okt"),
            ("november", "nov"),
            ("december", "dec"),
        ]
    )
    for name in names
}
"""Month names and abbreviations, without accents (matching also covers OCR accent loss)."""

_NUMERIC_DATE = re.compile(r"([0-9]{4})\s*[./-]\s*([0-9]{1,2})\s*[./-]\s*([0-9]{1,2})\.?")
_NAMED_DATE = re.compile(r"([0-9]{4})\.?\s*([^\W\d_]+)\.?\s*([0-9]{1,2})\.?")


def _strip_accents(s: str) -> str:
    decomposed = unicodedata.normalize("NFKD", s)
    return "".join(c for c in decomposed if not unicodedata.combining(c))


def parse_hu_date(text: str) -> date:
    """Parse year-first Hungarian dates: "2026.12.08.", "2026. december 8.", "2026-12-08", ..."""
    s = text.strip()
    try:
        if m := _NUMERIC_DATE.fullmatch(s):
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        if m := _NAMED_DATE.fullmatch(s):
            month = _MONTHS.get(_strip_accents(m.group(2)).casefold())
            if month is not None:
                return date(int(m.group(1)), month, int(m.group(3)))
    except ValueError:  # e.g. February 30
        pass
    raise ValueError(f"Not a valid Hungarian date: {text!r}")


# ---------------------------------------------------------------- currency

_CURRENCY_ALIASES: dict[str, Currency] = {
    "ft": "HUF",
    "huf": "HUF",
    "forint": "HUF",
    "eur": "EUR",
    "€": "EUR",
    "euró": "EUR",
    "euro": "EUR",
    "usd": "USD",
    "$": "USD",
    "us$": "USD",
    "dollár": "USD",
    "dollar": "USD",
}


def parse_currency(text: str) -> Currency:
    """Map a currency code, symbol or Hungarian name to HUF, EUR or USD."""
    key = text.strip().casefold().rstrip(".")
    try:
        return _CURRENCY_ALIASES[key]
    except KeyError:
        raise ValueError(f"Unknown currency: {text!r}") from None


# ---------------------------------------------------------------- identifiers

_SEPARATORS = re.compile(r"[\s-]")
_IBAN_SHAPE = re.compile(r"[A-Z]{2}[0-9]{2}[0-9A-Z]{11,30}")


def normalize_tax_number(text: str) -> str:
    """Canonical adószám "NNNNNNNN-N-NN". Checks shape only; see validators for check digits."""
    digits = _SEPARATORS.sub("", text)
    if len(digits) != 11 or not digits.isascii() or not digits.isdigit():
        raise ValueError(f"Not a tax number (need 11 digits): {text!r}")
    return f"{digits[:8]}-{digits[8]}-{digits[9:]}"


_EU_VAT_SHAPE = re.compile(r"[A-Z]{2}[0-9A-Z]{2,12}")


def normalize_eu_vat_number(text: str) -> str:
    """Canonical EU VAT number: upper case, no separators. Checks shape only."""
    compact = _SEPARATORS.sub("", text).upper()
    if _EU_VAT_SHAPE.fullmatch(compact) is None:
        raise ValueError(f"Not an EU VAT number: {text!r}")
    return compact


def normalize_bank_account(text: str) -> str:
    """Canonical "8-8" / "8-8-8" domestic account, or an IBAN without spaces in upper case."""
    compact = _SEPARATORS.sub("", text).upper()
    if compact[:2].isalpha():
        if _IBAN_SHAPE.fullmatch(compact):
            return compact
    elif len(compact) in (16, 24) and compact.isascii() and compact.isdigit():
        return "-".join(compact[i : i + 8] for i in range(0, len(compact), 8))
    raise ValueError(f"Not a bank account number: {text!r}")


def normalize_text(text: str) -> str:
    """For string comparison: NFC, case-folded, whitespace collapsed. Accents are kept."""
    return " ".join(unicodedata.normalize("NFC", text).casefold().split())
