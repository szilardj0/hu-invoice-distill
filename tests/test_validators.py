"""Validators (SPEC §4). Every expected value below was computed by hand; see comments.

Check digit rules (sources in docs/decisions.md):
- törzsszám: weights 9,7,3,1,9,7,3 over digits 1-7; check = (10 - sum % 10) % 10
- bank account: weights 9,7,3,1 repeating; digit 8 checks 1-7; digit 16 checks 9-15 (2x8);
  digit 24 checks 9-23 and digit 16 is free (3x8)
"""

from typing import Any

import pytest

from hu_invoice.schema import Invoice
from hu_invoice.validators import (
    Issue,
    giro_check_digit,
    is_valid_bank_account,
    is_valid_eu_vat_number,
    is_valid_hu_bank_account,
    is_valid_iban,
    is_valid_tax_number,
    tax_number_check_digit,
    validate_invoice,
)

# ---------------------------------------------------------------- check digit helpers


@pytest.mark.parametrize(
    ("digits", "expected"),
    [
        ("1234567", 6),  # 9+14+9+4+45+42+21 = 144 -> 6
        ("2468024", 2),  # 18+28+18+8+0+14+12 = 98 -> 2
        ("1300000", 0),  # 9+21 = 30 -> (10 - 0) % 10 = 0, the "10 -> 0" branch
        ("1000000", 1),  # 9 -> 1
    ],
)
def test_tax_number_check_digit(digits: str, expected: int) -> None:
    assert tax_number_check_digit(digits) == expected


@pytest.mark.parametrize(
    ("digits", "expected"),
    [
        ("1177300", 9),  # 9+7+21+7+27+0+0 = 71 -> 9
        ("1234567", 6),  # same weights as the tax number over 7 digits -> 6
        ("123456789012345", 2),  # 15 digits, weights 9731 9731 9731 973 -> 308 -> 2
        ("1300000", 0),  # sum 30 -> 0
    ],
)
def test_giro_check_digit(digits: str, expected: int) -> None:
    assert giro_check_digit(digits) == expected


# ---------------------------------------------------------------- tax number


@pytest.mark.parametrize(
    "value",
    [
        "12345676-2-41",
        "24680242-2-13",
        "13000000-2-41",  # check digit 0
        "12345676-1-02",  # lowest VAT code, lowest county
        "12345676-5-20",  # highest VAT code, last company county
        "12345676-2-22",  # first sole-proprietor county
        "12345676-2-40",  # last sole-proprietor county
        "12345676-2-44",
        "12345676-2-51",
        # Separators are ignored, exactly as normalize_tax_number ignores them:
        # validators judge the value, not its formatting.
        "12345676241",
        "12345676 - 2 - 41",
        "1234 5676-2-41",
        "1234567-6-2-41",
    ],
)
def test_valid_tax_numbers(value: str) -> None:
    assert is_valid_tax_number(value)


@pytest.mark.parametrize(
    "value",
    [
        "12345675-2-41",  # wrong check digit
        "13000001-2-41",  # wrong check digit where the right one is 0
        "12345676-0-41",  # VAT code 0
        "12345676-6-41",  # VAT code 6
        "12345676-2-01",  # county 01 unused
        "12345676-2-21",  # county 21 unused
        "12345676-2-45",
        "12345676-2-50",
        "12345676-2-52",
        "12345676-2-4",  # too short
        "12345676-2-411",  # too long
        "12345676-2-41x",  # trailing junk
        "12345676/2/41",  # not a separator
        "\uff11\uff12\uff13\uff14\uff15\uff16\uff17\uff16-2-41",  # full-width, not ASCII
        "",
    ],
)
def test_invalid_tax_numbers(value: str) -> None:
    assert not is_valid_tax_number(value)


# ---------------------------------------------------------------- EU VAT number


@pytest.mark.parametrize(
    "value",
    [
        "HU12345676",
        "HU13000000",
        "DE123456789",
        "ATU12345678",
        "hu12345676",  # case and separators are formatting, not value
        "HU 12345676",
    ],
)
def test_valid_eu_vat_numbers(value: str) -> None:
    assert is_valid_eu_vat_number(value)


@pytest.mark.parametrize(
    "value",
    [
        "HU12345675",  # wrong törzsszám check digit
        "HU1234567",  # too short
        "HU123456760",  # too long
        "HU1234567X",  # HU numbers are all digits
        "XX123456789",  # not an EU country
        "DE",  # no number
        "",
    ],
)
def test_invalid_eu_vat_numbers(value: str) -> None:
    assert not is_valid_eu_vat_number(value)


# ---------------------------------------------------------------- domestic bank account


@pytest.mark.parametrize(
    "value",
    [
        "11773009-12345676",
        "11773009 12345676",
        "1177300912345676",
        "11773009 - 12345676",  # spaced hyphen, accepted by normalize_bank_account too
        # 3x8: digit 24 = 2 covers digits 9-23 (sum 308). Digit 16 is 8, which would be
        # WRONG under a per-block rule (block "1234567?" needs 6), so this case pins the
        # decree's rule over the original SPEC wording.
        "11773009-12345678-90123452",
    ],
)
def test_valid_domestic_bank_accounts(value: str) -> None:
    assert is_valid_hu_bank_account(value)


@pytest.mark.parametrize(
    "value",
    [
        "11773008-12345676",  # first block check digit wrong
        "11773009-12345675",  # second block check digit wrong
        "11773009-12345678-90123453",  # 3x8 final check digit wrong
        "11773009-12345679-90123452",  # digit 16 is covered by digit 24's check
        "11773009-1234567",  # too short
        "11773009-12345676-1",
        "",
    ],
)
def test_invalid_domestic_bank_accounts(value: str) -> None:
    assert not is_valid_hu_bank_account(value)


# ---------------------------------------------------------------- IBAN
# HU42 1177 3016 1111 1018 0000 0000 is the widely published Hungarian example IBAN.
# HU28... and HU85... were computed with an independent scratch script (ISO 7064 mod 97).


@pytest.mark.parametrize(
    "value",
    [
        "HU42117730161111101800000000",
        "HU42 1177 3016 1111 1018 0000 0000",
        "HU28117730091234567600000000",  # 2x8 account padded with zeros
        "HU85117730091234567890123452",  # 3x8 account
        "DE89370400440532013000",  # published German example: other countries need mod 97 only
        "hu42117730161111101800000000",  # case and separators are formatting, not value
        "HU42-1177-3016-1111-1018-0000-0000",
    ],
)
def test_valid_ibans(value: str) -> None:
    assert is_valid_iban(value)


@pytest.mark.parametrize(
    "value",
    [
        "HU42117730161111101800000001",  # mod 97 fails
        "HU43117730161111101800000000",  # wrong IBAN check digits
        "HU4211773016111110180000000",  # HU IBAN must be 28 characters
        # mod 97 passes but the embedded domestic account fails its check digit:
        # 11773008... ("1177300" needs 9). Check digits recomputed for this BBAN by script.
        "HU53117730081234567600000000",
        # mod 97 passes but the BBAN is malformed (23 digits / letters). Computed by script.
        "HU7611773009123456760000000",
        "HU6611773009ABCDEFGH00000000",
        "HU42.1177.3016.1111.1018.0000.0000",  # dots are not IBAN separators
        "",
    ],
)
def test_invalid_ibans(value: str) -> None:
    assert not is_valid_iban(value)


def test_bank_account_accepts_either_form() -> None:
    assert is_valid_bank_account("11773009-12345676")
    assert is_valid_bank_account("HU28117730091234567600000000")
    assert not is_valid_bank_account("11773009-12345675")


# ---------------------------------------------------------------- whole-invoice checks


def _codes(issues: list[Issue]) -> set[str]:
    return {i.code for i in issues}


def _fields(issues: list[Issue]) -> set[str]:
    return {i.field for i in issues}


def test_consistent_invoice_has_no_issues(invoice_data: dict[str, Any]) -> None:
    assert validate_invoice(Invoice.model_validate(invoice_data)) == []


# --- parties


def test_invalid_seller_tax_number_is_reported(invoice_data: dict[str, Any]) -> None:
    invoice_data["seller"]["tax_number"] = "12345675-2-41"
    invoice_data["seller"]["eu_vat_number"] = None
    issues = validate_invoice(Invoice.model_validate(invoice_data))
    assert _codes(issues) == {"tax_number_invalid"}
    assert _fields(issues) == {"seller.tax_number"}


def test_eu_vat_number_must_match_tax_number(invoice_data: dict[str, Any]) -> None:
    invoice_data["seller"]["eu_vat_number"] = "HU24680242"  # valid, but another company's
    issues = validate_invoice(Invoice.model_validate(invoice_data))
    assert _codes(issues) == {"eu_vat_mismatch"}


def test_vat_group_member_may_show_the_groups_eu_vat_number(invoice_data: dict[str, Any]) -> None:
    # NAV spec 2.1.4: a VAT group's ID carries VAT code 5, a member's own number code 4, and
    # the community VAT number belongs to the group. So a code-4 number need not match it.
    invoice_data["seller"]["tax_number"] = "12345676-4-41"
    invoice_data["seller"]["eu_vat_number"] = "HU24680242"
    assert validate_invoice(Invoice.model_validate(invoice_data)) == []


def test_vat_group_id_must_match_its_eu_vat_number(invoice_data: dict[str, Any]) -> None:
    invoice_data["seller"]["tax_number"] = "12345676-5-41"
    invoice_data["seller"]["eu_vat_number"] = "HU24680242"
    assert _codes(validate_invoice(Invoice.model_validate(invoice_data))) == {"eu_vat_mismatch"}


def test_eu_vat_match_ignores_formatting(invoice_data: dict[str, Any]) -> None:
    invoice_data["seller"]["tax_number"] = "1234 5676-2-41"
    invoice_data["seller"]["eu_vat_number"] = "hu 12345676"
    assert validate_invoice(Invoice.model_validate(invoice_data)) == []


def test_eu_vat_mismatch_found_through_formatting(invoice_data: dict[str, Any]) -> None:
    invoice_data["seller"]["tax_number"] = "12345676 2 41"
    invoice_data["seller"]["eu_vat_number"] = "hu 24680242"
    assert _codes(validate_invoice(Invoice.model_validate(invoice_data))) == {"eu_vat_mismatch"}


def test_invalid_buyer_bank_account_is_reported(invoice_data: dict[str, Any]) -> None:
    invoice_data["buyer"]["bank_account"] = "11773009-12345675"
    issues = validate_invoice(Invoice.model_validate(invoice_data))
    assert _codes(issues) == {"bank_account_invalid"}
    assert _fields(issues) == {"buyer.bank_account"}


def test_invalid_eu_vat_number_is_reported(invoice_data: dict[str, Any]) -> None:
    invoice_data["buyer"]["eu_vat_number"] = "XX123"
    assert _codes(validate_invoice(Invoice.model_validate(invoice_data))) == {"eu_vat_invalid"}


# --- line arithmetic (HUF tolerance 1)


def test_line_net_within_one_huf_is_accepted(invoice_data: dict[str, Any]) -> None:
    # 2 x 15000 = 30000; printed 30001 (diff 1). Keep VAT/gross/totals consistent with 30001:
    # 27 % of 30001 = 8100.27 -> 8100 printed (diff 0.27), gross 38101, totals +1.
    line = invoice_data["line_items"][0]
    line["net_amount"] = 30001
    line["gross_amount"] = 38101
    invoice_data["total_net"] = 80001
    invoice_data["total_gross"] = 90601
    assert validate_invoice(Invoice.model_validate(invoice_data)) == []


def test_line_net_off_by_two_huf_is_reported(invoice_data: dict[str, Any]) -> None:
    line = invoice_data["line_items"][0]
    line["net_amount"] = 30002
    line["gross_amount"] = 38102
    invoice_data["total_net"] = 80002
    invoice_data["total_gross"] = 90602
    issues = validate_invoice(Invoice.model_validate(invoice_data))
    assert _codes(issues) == {"line_net_mismatch"}
    assert _fields(issues) == {"line_items[0].net_amount"}


def test_wrong_vat_for_rate_is_reported(invoice_data: dict[str, Any]) -> None:
    # 27 % of 30000 is 8100. 8200 with matching gross/totals isolates the rate check.
    line = invoice_data["line_items"][0]
    line["vat_amount"] = 8200
    line["gross_amount"] = 38200
    invoice_data["total_vat"] = 10700
    invoice_data["total_gross"] = 90700
    issues = validate_invoice(Invoice.model_validate(invoice_data))
    assert _codes(issues) == {"line_vat_rate_mismatch"}


@pytest.mark.parametrize("code", ["AAM", "TAM", "KBAET", "EAM", "ATK", "EUFAD37", "FAD", "0"])
def test_zero_vat_codes_with_zero_vat_are_consistent(
    invoice_data: dict[str, Any], code: str
) -> None:
    line = invoice_data["line_items"][0]
    line["vat_rate"] = code
    line["vat_amount"] = 0
    line["gross_amount"] = 30000
    invoice_data["total_vat"] = 2500
    invoice_data["total_gross"] = 82500
    assert validate_invoice(Invoice.model_validate(invoice_data)) == []


@pytest.mark.parametrize("code", ["AAM", "EUE", "HO", "FAD"])
def test_non_percentage_code_with_vat_charged_is_reported(
    invoice_data: dict[str, Any], code: str
) -> None:
    # NAV spec, error 71/72 and warning 595: exempt, out-of-scope (EUE and HO included) and
    # domestic reverse-charge lines must carry zero VAT. Foreign VAT is not shown as line VAT.
    invoice_data["line_items"][0]["vat_rate"] = code  # VAT stays 8100
    assert _codes(validate_invoice(Invoice.model_validate(invoice_data))) == {
        "line_vat_rate_mismatch"
    }


def test_line_gross_not_net_plus_vat_is_reported(invoice_data: dict[str, Any]) -> None:
    line = invoice_data["line_items"][0]
    line["gross_amount"] = 38200  # 30000 + 8100 = 38100
    # Totals stay correct, so the line grosses (38200 + 52500 = 90700) no longer sum to them.
    assert _codes(validate_invoice(Invoice.model_validate(invoice_data))) == {
        "line_gross_mismatch",
        "total_gross_mismatch",
    }


def test_missing_line_vat_and_gross_skip_those_checks(invoice_data: dict[str, Any]) -> None:
    line = invoice_data["line_items"][0]
    line["vat_amount"] = None
    line["gross_amount"] = None
    assert validate_invoice(Invoice.model_validate(invoice_data)) == []


# --- EUR tolerance 0.01


def _eur_invoice(invoice_data: dict[str, Any], net: str) -> Invoice:
    # 3 x 33.33 = 99.99. Single exempt line so VAT is 0 and gross equals net.
    invoice_data["currency"] = "EUR"
    invoice_data["line_items"] = [
        {
            "description": "Consulting",
            "quantity": "3",
            "unit": "óra",
            "unit_price_net": "33.33",
            "vat_rate": "EUFAD37",
            "net_amount": net,
            "vat_amount": "0",
            "gross_amount": net,
        }
    ]
    invoice_data["total_net"] = net
    invoice_data["total_vat"] = "0"
    invoice_data["total_gross"] = net
    return Invoice.model_validate(invoice_data)


def test_eur_line_within_one_cent_is_accepted(invoice_data: dict[str, Any]) -> None:
    assert validate_invoice(_eur_invoice(invoice_data, "100.00")) == []  # diff 0.01


def test_eur_line_off_by_two_cents_is_reported(invoice_data: dict[str, Any]) -> None:
    issues = validate_invoice(_eur_invoice(invoice_data, "100.01"))  # diff 0.02
    assert _codes(issues) == {"line_net_mismatch"}


# --- totals (tolerance: 1 HUF per line)


def test_total_net_within_line_count_tolerance_is_accepted(invoice_data: dict[str, Any]) -> None:
    invoice_data["total_net"] = 80002  # 2 lines -> tolerance 2
    invoice_data["total_gross"] = 90602
    assert validate_invoice(Invoice.model_validate(invoice_data)) == []


def test_total_net_beyond_tolerance_is_reported(invoice_data: dict[str, Any]) -> None:
    invoice_data["total_net"] = 80003
    invoice_data["total_gross"] = 90603  # = net + VAT, but 3 away from the line grosses (90600)
    assert _codes(validate_invoice(Invoice.model_validate(invoice_data))) == {
        "total_net_mismatch",
        "total_gross_mismatch",
    }


def test_total_vat_not_sum_of_lines_is_reported(invoice_data: dict[str, Any]) -> None:
    invoice_data["total_vat"] = 10700
    invoice_data["total_gross"] = 90700  # = net + VAT, but 100 away from the line grosses
    assert _codes(validate_invoice(Invoice.model_validate(invoice_data))) == {
        "total_vat_mismatch",
        "total_gross_mismatch",
    }


def test_total_gross_not_net_plus_vat_is_reported(invoice_data: dict[str, Any]) -> None:
    invoice_data["total_gross"] = 90700
    codes = _codes(validate_invoice(Invoice.model_validate(invoice_data)))
    # 90700 is off from both net+VAT (90600) and the sum of line grosses (90600).
    assert codes == {"total_gross_mismatch"}


def test_total_vat_unchecked_when_a_line_vat_is_missing(invoice_data: dict[str, Any]) -> None:
    invoice_data["line_items"][1]["vat_amount"] = None
    invoice_data["line_items"][1]["gross_amount"] = None
    # 10600 can no longer be compared with a line sum; net + VAT = gross still holds.
    assert validate_invoice(Invoice.model_validate(invoice_data)) == []


def test_storno_with_negated_amounts_is_consistent(invoice_data: dict[str, Any]) -> None:
    invoice_data["invoice_type"] = "storno"
    for line in invoice_data["line_items"]:
        line["quantity"] = -line["quantity"]
        for key in ("net_amount", "vat_amount", "gross_amount"):
            line[key] = -line[key]
    for key in ("total_net", "total_vat", "total_gross"):
        invoice_data[key] = -invoice_data[key]
    assert validate_invoice(Invoice.model_validate(invoice_data)) == []


# --- dates


def test_due_date_on_issue_date_is_accepted(invoice_data: dict[str, Any]) -> None:
    invoice_data["due_date"] = invoice_data["issue_date"]
    assert validate_invoice(Invoice.model_validate(invoice_data)) == []


def test_due_date_before_issue_date_is_reported(invoice_data: dict[str, Any]) -> None:
    invoice_data["due_date"] = "2026-03-01"
    assert _codes(validate_invoice(Invoice.model_validate(invoice_data))) == {"due_before_issue"}


@pytest.mark.parametrize(
    ("delivery", "ok"),
    [
        ("2025-12-02", True),  # 90 days before 2026-03-02 (31+31+28)
        ("2025-12-01", False),  # 91 days before
        ("2026-05-31", True),  # 90 days after (29+30+31)
        ("2026-06-01", False),  # 91 days after
    ],
)
def test_delivery_date_window_is_90_days(
    invoice_data: dict[str, Any], delivery: str, ok: bool
) -> None:
    invoice_data["delivery_date"] = delivery
    invoice_data["due_date"] = None
    issues = validate_invoice(Invoice.model_validate(invoice_data))
    assert (issues == []) is ok
    if not ok:
        assert _codes(issues) == {"delivery_far_from_issue"}
