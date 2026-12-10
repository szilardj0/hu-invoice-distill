"""Value-presence check: every non-null label value must be readable in the invoice text."""

from decimal import Decimal
from typing import Any

import pytest

from hu_invoice.schema import Invoice
from hu_invoice.value_presence import _number_positions, missing_values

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


@pytest.mark.parametrize(
    ("snippet", "found"),
    [
        ("EUFAD37 38100", True),  # a code then a plain number: a group has exactly 3 digits
        ("7 38100", True),
        ("1.38100", False),  # could be the decimal 1.381 (plain_dot style)
        ("1 381 00", False),  # not the value at all
        ("12 038 100", False),  # "038 100" can't follow a space; "38 100" is inside it
        ("1,38100", False),  # could be the fraction of 1,38100
    ],
)
def test_digit_and_separator_before_a_number(snippet: str, found: bool) -> None:
    text = f"Összesen:  {snippet}  Ft"
    assert bool(_number_positions(text, Decimal("38100"))) is found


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


# ---------------------------------------------------------------- review fixes


def _storno(invoice_data: dict[str, Any]) -> tuple[Invoice, str]:
    data = invoice_data
    data["invoice_type"] = "storno"
    for li in data["line_items"]:
        for k in ("quantity", "net_amount", "vat_amount", "gross_amount"):
            li[k] = -li[k]
    for k in ("total_net", "total_vat", "total_gross"):
        data[k] = -data[k]
    lines = {
        "Szoftverfejlesztés    2       óra     15 000     27%   30 000   8 100   38 100":
        "Szoftverfejlesztés    -2      óra     15 000     27%   -30 000   -8 100   -38 100",
        "Szakkönyv előfizetés  1       hó      50.000     5 %   50.000   2.500   52.500":
        "Szakkönyv előfizetés  -1      hó      50.000     5 %   -50.000   -2.500   -52.500",
        "80 000 Ft   ÁFA: 10 600 Ft   Fizetendő: 90 600 Ft":
        "-80 000 Ft   ÁFA: -10 600 Ft   Fizetendő: -90 600 Ft",
    }  # fmt: skip
    text = TEXT
    for a, b in lines.items():
        assert text.count(a) == 1
        text = text.replace(a, b)
    return _inv(data), "SZTORNÓ\n" + text


def test_negative_amounts_need_their_minus_sign(invoice_data: dict[str, Any]) -> None:
    inv, text = _storno(invoice_data)
    assert missing_values(inv, text) == []
    assert "total_gross" in missing_values(inv, text.replace("-90 600", "90 600"))
    assert "total_gross" not in missing_values(inv, text.replace("-90 600", "(90 600)"))
    assert "total_gross" not in missing_values(inv, text.replace("-90 600", chr(0x2212) + "90 600"))


def test_positive_amount_printed_negative_is_missing(invoice_data: dict[str, Any]) -> None:
    text = TEXT.replace("Fizetendő: 90 600", "Fizetendő: -90 600")
    assert "total_gross" in missing_values(_inv(invoice_data), text)


def test_hyphen_inside_an_identifier_is_not_a_minus(invoice_data: dict[str, Any]) -> None:
    invoice_data["line_items"][0]["quantity"] = 42
    invoice_data["line_items"][0]["net_amount"] = 630000
    # "00042" in the invoice number must not count; the quantity is not printed anywhere else.
    text = TEXT.replace("Szoftverfejlesztés    2 ", "Szoftverfejlesztés    ? ")
    assert "line_items[0].quantity" in missing_values(_inv(invoice_data), text)


def test_equal_values_need_one_occurrence_per_field(invoice_data: dict[str, Any]) -> None:
    # Issue and delivery date are both 2026-03-02: dropping one of them is caught.
    text = TEXT.replace("Teljesítés: 2026.03.02.", "")
    missing = missing_values(_inv(invoice_data), text)
    assert {"issue_date", "delivery_date"} <= set(missing)
    # Unit price 50 000 == net 50 000 on line 2: printing it once is not enough.
    text = TEXT.replace("hó      50.000     5 %   50.000", "hó                 5 %   50.000")
    assert "line_items[1].unit_price_net" in missing_values(_inv(invoice_data), text)


def test_one_rate_mention_does_not_cover_several_lines(invoice_data: dict[str, Any]) -> None:
    invoice_data["line_items"][1].update(vat_rate="27", vat_amount=13500, gross_amount=63500)
    invoice_data.update(total_vat=21600, total_gross=101600)
    text = (
        TEXT.replace("2.500   52.500", "13.500   63.500")
        .replace("10 600", "21 600")
        .replace("90 600", "101 600")
    )
    assert missing_values(_inv(invoice_data), text.replace("5 %", "27%")) == []
    assert "line_items[1].vat_rate" in missing_values(_inv(invoice_data), text.replace("5 %", "  "))


def test_text_fields_must_match_whole_words(invoice_data: dict[str, Any]) -> None:
    text = TEXT.replace("Kovács és Társa Bt.", "Kovács és Társa Bt.x")
    assert "buyer.name" in missing_values(_inv(invoice_data), text)
    text = TEXT.replace("Fő tér 1.", "Fő tér 12.")
    assert "buyer.address" in missing_values(_inv(invoice_data), text)


def test_identifier_must_not_be_part_of_a_longer_one(invoice_data: dict[str, Any]) -> None:
    text = TEXT.replace("SZ-2026/00042", "SZ-2026/000421")
    assert "invoice_number" in missing_values(_inv(invoice_data), text)
    text = TEXT.replace("11773009-12345676", "1177 3009 1234 5676")  # spacing only
    assert "seller.bank_account" not in missing_values(_inv(invoice_data), text)


def test_payment_word_must_follow_a_payment_label(invoice_data: dict[str, Any]) -> None:
    invoice_data["payment_method"] = "other"
    text = TEXT.replace("átutalás", "") + "\nEgyéb nemzetközi ügylethez kapcsolódó adómentesség."
    assert "payment_method" in missing_values(_inv(invoice_data), text)
    text = TEXT.replace("átutalás", "egyéb")
    assert "payment_method" not in missing_values(_inv(invoice_data), text)
    invoice_data["payment_method"] = "card"
    text = TEXT.replace("Fizetési mód: átutalás", "Fizetés módja: bankkártyával")
    assert "payment_method" not in missing_values(_inv(invoice_data), text)


def test_payment_word_under_a_payment_column_header(invoice_data: dict[str, Any]) -> None:
    body = TEXT.replace("Fizetési mód: átutalás", "")
    table = (
        "Teljesítés          Fizetési mód        Pénznem\n"
        "2026. 03. 02.       Banki átutalás      Ft\n"
    )
    assert "payment_method" not in missing_values(_inv(invoice_data), body + table)
    # A header cell wrapping onto a second line does not hide the value below it.
    wrapped = "Fizetési mód        Fizetési\n                    határidő\nÁtutalás\n"
    assert "payment_method" not in missing_values(_inv(invoice_data), body + wrapped)
    # The payment word in another column does not count.
    shifted = "Fizetési mód        Pénznem\nLásd lent           átutalás\n"
    assert "payment_method" in missing_values(_inv(invoice_data), body + shifted)


def test_normal_invoice_must_not_claim_another_type(invoice_data: dict[str, Any]) -> None:
    assert "invoice_type" in missing_values(_inv(invoice_data), "SZTORNÓ " + TEXT)


def test_swapped_seller_and_buyer_are_reported(invoice_data: dict[str, Any]) -> None:
    text = (
        TEXT.replace("Eladó: Példa Szoftver Kft.", "Eladó: @@")
        .replace("Vevő: Kovács és Társa Bt.", "Vevő: Példa Szoftver Kft.")
        .replace("Eladó: @@", "Eladó: Kovács és Társa Bt.")
    )
    missing = missing_values(_inv(invoice_data), text)
    assert {"seller.name", "buyer.name"} <= set(missing)


def test_role_label_on_its_own_line_counts(invoice_data: dict[str, Any]) -> None:
    text = TEXT.replace("Vevő: Kovács és Társa Bt.", "Vevő:\nPélda Szoftver Kft.")
    assert "seller.name" in missing_values(_inv(invoice_data), text)
    # A two-column header ("Eladó:   Vevő:" then both names) is not a swap.
    two_col = TEXT.replace(
        "Eladó: Példa Szoftver Kft.", "Eladó:          Vevő:\nPélda Szoftver Kft.    Kovács"
    )
    assert "seller.name" not in missing_values(_inv(invoice_data), two_col)
