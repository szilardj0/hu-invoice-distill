"""Parsing Hungarian number, date and currency formats, and canonical identifier formatting."""

from datetime import date
from decimal import Decimal

import pytest

from hu_invoice.normalize import (
    normalize_bank_account,
    normalize_eu_vat_number,
    normalize_tax_number,
    normalize_text,
    parse_currency,
    parse_hu_date,
    parse_hu_number,
)

# ---------------------------------------------------------------- numbers

NBSP = "\u00a0"
NARROW_NBSP = "\u202f"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        # SPEC §5.2 formats
        ("1 234 567,50", "1234567.50"),
        ("1.234.567,50", "1234567.50"),
        ("1234567,5", "1234567.5"),
        # space variants used as thousands separators
        (f"1{NBSP}234{NBSP}567,50", "1234567.50"),
        (f"1{NARROW_NBSP}234,00", "1234.00"),
        # comma alone is the Hungarian decimal separator
        ("0,27", "0.27"),
        ("1,234", "1.234"),
        # a single dot followed by exactly three digits is a thousands separator
        ("1.234", "1234"),
        ("12.500", "12500"),
        # otherwise a lone dot is a decimal point (machine exports)
        ("12.5", "12.5"),
        ("1234.56", "1234.56"),
        # both separators: the last one is the decimal separator
        ("1,234,567.50", "1234567.50"),
        # integers, signs, surrounding whitespace
        ("90600", "90600"),
        ("  42  ", "42"),
        ("-1 234,50", "-1234.50"),
        ("\u22121 234,50", "-1234.50"),  # Unicode minus sign
        ("+5", "5"),
        ("0", "0"),
    ],
)
def test_parse_hu_number(text: str, expected: str) -> None:
    result = parse_hu_number(text)
    assert isinstance(result, Decimal)
    assert result == Decimal(expected)


def test_parse_hu_number_keeps_trailing_zeros() -> None:
    # "1 234,50" should read back as 1234.50, not 1234.5: the value-presence check
    # and rendering depend on the written precision.
    assert str(parse_hu_number("1 234,50")) == "1234.50"


@pytest.mark.parametrize(
    "text",
    ["", "   ", "abc", "1,2,3,4.5.6", "12-34", "1 23", "1.23.45", "--5", "1,", ",5", "Ft"],
)
def test_parse_hu_number_rejects_garbage(text: str) -> None:
    with pytest.raises(ValueError, match="number"):
        parse_hu_number(text)


# ---------------------------------------------------------------- dates


@pytest.mark.parametrize(
    "text",
    [
        "2026.12.08.",
        "2026. 12. 08.",
        "2026.12.08",
        "2026. december 8.",
        "2026. December 8.",
        "2026. dec. 8.",
        "2026 december 8",
        "2026-12-08",
        "2026/12/08",
        "2026.12.8.",
        "  2026.12.08.  ",
    ],
)
def test_parse_hu_date_formats(text: str) -> None:
    assert parse_hu_date(text) == date(2026, 12, 8)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("2026. január 5.", date(2026, 1, 5)),
        ("2026. február 5.", date(2026, 2, 5)),
        ("2026. febr. 5.", date(2026, 2, 5)),
        ("2026. március 5.", date(2026, 3, 5)),
        ("2026. márc. 5.", date(2026, 3, 5)),
        ("2026. április 5.", date(2026, 4, 5)),
        ("2026. ápr. 5.", date(2026, 4, 5)),
        ("2026. május 5.", date(2026, 5, 5)),
        ("2026. máj. 5.", date(2026, 5, 5)),
        ("2026. június 5.", date(2026, 6, 5)),
        ("2026. jún. 5.", date(2026, 6, 5)),
        ("2026. július 5.", date(2026, 7, 5)),
        ("2026. júl. 5.", date(2026, 7, 5)),
        ("2026. augusztus 5.", date(2026, 8, 5)),
        ("2026. aug. 5.", date(2026, 8, 5)),
        ("2026. szeptember 5.", date(2026, 9, 5)),
        ("2026. szept. 5.", date(2026, 9, 5)),
        ("2026. október 5.", date(2026, 10, 5)),
        ("2026. okt. 5.", date(2026, 10, 5)),
        ("2026. november 5.", date(2026, 11, 5)),
        ("2026. nov. 5.", date(2026, 11, 5)),
        ("2026. december 31.", date(2026, 12, 31)),
        # OCR noise drops accents
        ("2026. marcius 5.", date(2026, 3, 5)),
        ("2026. aprilis 5.", date(2026, 4, 5)),
        ("2026. oktober 5.", date(2026, 10, 5)),
    ],
)
def test_parse_hu_date_month_names(text: str, expected: date) -> None:
    assert parse_hu_date(text) == expected


@pytest.mark.parametrize(
    "text",
    [
        "",
        "2026.02.30.",  # no such day
        "2026.13.01.",  # no such month
        "2026. foo 5.",  # not a month
        "08.12.2026",  # day-first order is not a Hungarian format
        "2026.12",  # no day
        "tegnap",
    ],
)
def test_parse_hu_date_rejects_invalid(text: str) -> None:
    with pytest.raises(ValueError, match="date"):
        parse_hu_date(text)


# ---------------------------------------------------------------- currency


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Ft", "HUF"),
        ("Ft.", "HUF"),
        ("HUF", "HUF"),
        ("huf", "HUF"),
        ("forint", "HUF"),
        ("Forint", "HUF"),
        ("EUR", "EUR"),
        ("€", "EUR"),
        ("euró", "EUR"),
        ("Euro", "EUR"),
        ("USD", "USD"),
        ("$", "USD"),
        ("US$", "USD"),
        ("dollár", "USD"),
        (" EUR ", "EUR"),
    ],
)
def test_parse_currency(text: str, expected: str) -> None:
    assert parse_currency(text) == expected


@pytest.mark.parametrize("text", ["", "GBP", "£", "korona", "F"])
def test_parse_currency_rejects_unknown(text: str) -> None:
    with pytest.raises(ValueError, match="currency"):
        parse_currency(text)


# ---------------------------------------------------------------- identifiers


@pytest.mark.parametrize(
    "text",
    ["12345676-2-41", "12345676241", "12345676 2 41", " 12345676-2-41 ", "1234 5676-2-41"],
)
def test_normalize_tax_number(text: str) -> None:
    assert normalize_tax_number(text) == "12345676-2-41"


@pytest.mark.parametrize("text", ["1234567-2-41", "123456762411", "abc", ""])
def test_normalize_tax_number_rejects_wrong_digit_count(text: str) -> None:
    with pytest.raises(ValueError, match="tax number"):
        normalize_tax_number(text)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("11773009-12345676", "11773009-12345676"),
        ("1177300912345676", "11773009-12345676"),
        ("11773009 12345676", "11773009-12345676"),
        ("117730091234567890123452", "11773009-12345678-90123452"),
        ("11773009 - 12345678 - 90123452", "11773009-12345678-90123452"),
        ("HU42 1177 3016 1111 1018 0000 0000", "HU42117730161111101800000000"),
        ("hu42117730161111101800000000", "HU42117730161111101800000000"),
    ],
)
def test_normalize_bank_account(text: str, expected: str) -> None:
    assert normalize_bank_account(text) == expected


@pytest.mark.parametrize("text", ["1177300912345", "", "abc"])
def test_normalize_bank_account_rejects_malformed(text: str) -> None:
    with pytest.raises(ValueError, match="bank account"):
        normalize_bank_account(text)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("HU12345676", "HU12345676"),
        ("hu12345676", "HU12345676"),
        ("HU 1234 5676", "HU12345676"),
        ("HU-12345676", "HU12345676"),
        ("atu12345678", "ATU12345678"),
    ],
)
def test_normalize_eu_vat_number(text: str, expected: str) -> None:
    assert normalize_eu_vat_number(text) == expected


@pytest.mark.parametrize("text", ["", "HU", "12345676", "HU1234/5676", "HU1234567890123"])
def test_normalize_eu_vat_number_rejects_malformed(text: str) -> None:
    with pytest.raises(ValueError, match="EU VAT number"):
        normalize_eu_vat_number(text)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Példa Szoftver Kft.", "példa szoftver kft."),
        ("  PÉLDA   Szoftver\tKft. ", "példa szoftver kft."),
        (f"Váci{NBSP}utca 12.", "váci utca 12."),
        ("Line one\nline two", "line one line two"),
    ],
)
def test_normalize_text_casefolds_and_collapses_whitespace(text: str, expected: str) -> None:
    assert normalize_text(text) == expected


def test_normalize_text_keeps_accents() -> None:
    # "ő" vs "ö" is a real difference in names; accent loss is an error, not noise.
    assert normalize_text("Kőműves") != normalize_text("Kömüves")


def test_normalize_text_unifies_composed_and_decomposed_accents() -> None:
    composed = "á"  # á
    decomposed = "a\u0301"  # a + combining acute
    assert normalize_text(composed) == normalize_text(decomposed)


# ---------------------------------------------------------------- dot-decimal mode
# Machine exports often use a decimal point. "2.500" is 2500 in Hungarian text but 2.5 there,
# so callers that know (or want to try) the export convention pass dot_decimal=True.


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("2.500", "2.500"),
        ("1234.56", "1234.56"),
        ("1,234.56", "1234.56"),
        ("1,234,567", "1234567"),
        ("1 234.5", "1234.5"),
        ("-0.25", "-0.25"),
        ("42", "42"),
    ],
)
def test_parse_number_dot_decimal(text: str, expected: str) -> None:
    result = parse_hu_number(text, dot_decimal=True)
    assert result == Decimal(expected)
    assert str(result) == expected.replace(",", "")


@pytest.mark.parametrize("text", ["1.234.567", "1 234,50", "1,5", "1.2.3"])
def test_parse_number_dot_decimal_rejects_comma_decimals(text: str) -> None:
    with pytest.raises(ValueError, match="number"):
        parse_hu_number(text, dot_decimal=True)


def test_default_mode_still_reads_dot_groups_as_thousands() -> None:
    assert parse_hu_number("2.500") == Decimal("2500")
