"""Rendering Hungarian number and date formats (SPEC §5.2)."""

from datetime import date
from decimal import Decimal

import pytest

from hu_invoice.generator.formatting import (
    DATE_STYLES,
    NUMBER_STYLES,
    format_amount,
    format_date,
    format_quantity,
)
from hu_invoice.normalize import parse_hu_date, parse_hu_number


@pytest.mark.parametrize(
    ("value", "style", "decimals", "expected"),
    [
        ("1234567.50", "space_comma", 2, "1 234 567,50"),
        ("1234567.50", "dot_comma", 2, "1.234.567,50"),
        ("1234567.50", "plain_comma", 2, "1234567,5"),  # SPEC's trimmed form
        ("1234567.50", "plain_dot", 2, "1234567.50"),  # machine export
        ("90600", "space_comma", 0, "90 600"),
        ("90600", "dot_comma", 0, "90.600"),
        ("90600", "plain_comma", 0, "90600"),
        ("999", "space_comma", 0, "999"),
        ("1000", "dot_comma", 0, "1.000"),
        ("-30000", "space_comma", 0, "-30 000"),
        ("-1234.5", "dot_comma", 2, "-1.234,50"),
        ("0", "space_comma", 2, "0,00"),
        ("12.00", "plain_comma", 2, "12"),
    ],
)
def test_format_amount(value: str, style: str, decimals: int, expected: str) -> None:
    assert format_amount(Decimal(value), style, decimals) == expected


@pytest.mark.parametrize(
    ("value", "style", "expected"),
    [
        ("2", "space_comma", "2"),
        ("2.5", "space_comma", "2,5"),
        ("3.25", "dot_comma", "3,25"),
        ("1500", "dot_comma", "1.500"),
        ("2.5", "plain_dot", "2.5"),
        ("-4", "plain_comma", "-4"),
    ],
)
def test_format_quantity_shows_only_needed_decimals(value: str, style: str, expected: str) -> None:
    assert format_quantity(Decimal(value), style) == expected


@pytest.mark.parametrize(
    ("style", "expected"),
    [
        ("dotted", "2026.12.08."),
        ("spaced", "2026. 12. 08."),
        ("long", "2026. december 8."),
        ("iso", "2026-12-08"),
    ],
)
def test_format_date(style: str, expected: str) -> None:
    assert format_date(date(2026, 12, 8), style) == expected


@pytest.mark.parametrize("style", NUMBER_STYLES)
@pytest.mark.parametrize(
    "value", ["0", "7", "999", "1000", "12345.67", "-30000", "1234567.5", "0.25", "100000000"]
)
def test_every_number_style_parses_back(style: str, value: str) -> None:
    v = Decimal(value)
    text = format_amount(v, style, 2)
    assert parse_hu_number(text, dot_decimal=style == "plain_dot") == v


@pytest.mark.parametrize("style", DATE_STYLES)
@pytest.mark.parametrize("d", [date(2024, 1, 1), date(2025, 2, 28), date(2026, 11, 30)])
def test_every_date_style_parses_back(style: str, d: date) -> None:
    assert parse_hu_date(format_date(d, style)) == d
