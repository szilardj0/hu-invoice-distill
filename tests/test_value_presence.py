"""Value-presence check: every non-null label value must be readable in the invoice text."""

from typing import Any

import pytest

from hu_invoice.schema import Invoice
from hu_invoice.value_presence import missing_values

# Hand-written rendering of tests/conftest.py's invoice, in mixed styles on purpose.
TEXT = """
SZÁMLA   Sorszám: SZ-2026/00042
Kelte: 2026. március 2.   Teljesítés: 2026.03.02.   Fizetési határidő: 2026-03-10
Fizetési mód: átutalás   Pénznem: HUF

Eladó: Példa Szoftver Kft.
1052 Budapest, Váci utca 12. 3/4.
Adószám: 12345676-2-41   Közösségi adószám: HU12345676
Bankszámla: 11773009-12345676

Vevő: Kovács és Társa Bt.
2000 Szentendre,
Fő tér 1.
Adószám: 24680242-2-13

Megnevezés            Menny.  Egység  Egységár   ÁFA   Nettó    ÁFA     Bruttó
Szoftverfejlesztés    2       óra     15 000     27%   30 000   8 100   38 100
Szakkönyv előfizetés  1       hó      50.000     5 %   50.000   2.500   52.500

Nettó összesen: 80 000 Ft   ÁFA: 10 600 Ft   Fizetendő: 90 600 Ft
"""


def _inv(data: dict[str, Any]) -> Invoice:
    return Invoice.model_validate(data)


def test_complete_text_has_nothing_missing(invoice_data: dict[str, Any]) -> None:
    assert missing_values(_inv(invoice_data), TEXT) == []


@pytest.mark.parametrize(
    ("needle", "replacement", "path"),
    [
        ("SZ-2026/00042", "SZ-2026/00043", "invoice_number"),
        (
            "6. március 2.   Teljesítés: 2026.03.02.",
            "6. március 3.   Teljesítés: 2026.03.03.",
            "issue_date",
        ),
        ("2026-03-10", "2026-03-11", "due_date"),
        ("átutalás", "fizetés", "payment_method"),
        ("HU12345676", "HU", "seller.eu_vat_number"),
        ("11773009-12345676", "11773009-1234567", "seller.bank_account"),
        ("Fő tér 1.", "Fő tér 2.", "buyer.address"),
        ("24680242-2-13", "24680242-2-14", "buyer.tax_number"),
        ("Szakkönyv előfizetés", "Szakkönyv", "line_items[1].description"),
        ("15 000", "15 001", "line_items[0].unit_price_net"),
        ("   5 %", "   6 %", "line_items[1].vat_rate"),
        ("   8 100   ", "   8 101   ", "line_items[0].vat_amount"),
        ("90 600 Ft", "90 601 Ft", "total_gross"),
    ],
)
def test_changed_value_is_reported_by_path(
    invoice_data: dict[str, Any], needle: str, replacement: str, path: str
) -> None:
    assert TEXT.count(needle) == 1
    assert path in missing_values(_inv(invoice_data), TEXT.replace(needle, replacement))


def test_number_must_not_match_inside_a_longer_number(invoice_data: dict[str, Any]) -> None:
    # "38 100" must not be satisfied by "138 100" or "38 1000".
    text = TEXT.replace("38 100", "138 100")
    assert "line_items[0].gross_amount" in missing_values(_inv(invoice_data), text)


def test_null_fields_are_not_required(invoice_data: dict[str, Any]) -> None:
    invoice_data["seller"]["bank_account"] = None
    invoice_data["due_date"] = None
    text = TEXT.replace("Bankszámla: 11773009-12345676", "").replace("2026-03-10", "")
    assert missing_values(_inv(invoice_data), text) == []


def test_negative_amounts_may_be_printed_with_a_minus(invoice_data: dict[str, Any]) -> None:
    invoice_data["invoice_type"] = "storno"
    invoice_data["total_gross"] = -90600
    text = TEXT.replace("Fizetendő: 90 600 Ft", "Fizetendő: -90 600 Ft") + "\nSztornó számla"
    assert missing_values(_inv(invoice_data), text) == []


def test_invoice_type_needs_its_label(invoice_data: dict[str, Any]) -> None:
    invoice_data["invoice_type"] = "advance"
    assert "invoice_type" in missing_values(_inv(invoice_data), TEXT)
    assert "invoice_type" not in missing_values(_inv(invoice_data), TEXT + "\nELŐLEGSZÁMLA")


def test_reverse_charge_code_or_phrase_counts(invoice_data: dict[str, Any]) -> None:
    invoice_data["line_items"][0]["vat_rate"] = "FAD"
    text = TEXT.replace("27%", "FAD")
    assert "line_items[0].vat_rate" not in missing_values(_inv(invoice_data), text)
    text = TEXT.replace("27%", "fordított adózás")
    assert "line_items[0].vat_rate" not in missing_values(_inv(invoice_data), text)


def test_dot_decimal_export_numbers_are_found(invoice_data: dict[str, Any]) -> None:
    invoice_data["currency"] = "EUR"
    invoice_data["line_items"][0]["quantity"] = "2.5"
    text = TEXT.replace("Szoftverfejlesztés    2 ", "Szoftverfejlesztés    2.500 ").replace(
        "HUF", "EUR"
    )
    assert "line_items[0].quantity" not in missing_values(_inv(invoice_data), text)


def test_currency_needs_a_matching_word_or_symbol(invoice_data: dict[str, Any]) -> None:
    invoice_data["currency"] = "EUR"
    assert "currency" in missing_values(_inv(invoice_data), TEXT)  # only Ft / HUF printed
    assert "currency" not in missing_values(_inv(invoice_data), TEXT + " Összesen EUR-ban")
