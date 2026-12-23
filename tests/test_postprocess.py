"""Tax-number repair from the NAV county code (src/hu_invoice/postprocess.py)."""

import copy
import json
from typing import Any

from hu_invoice.postprocess import (
    allowed_codes,
    county_code,
    postal_code,
    repair_output,
    repair_tax_numbers,
)

TABLE = {"2000": 13, "7400": 14, "7100": 17}
PEST = "2000 Szentendre, Béke utca 21."
SOMOGY = "7400 Kaposvár, Kölcsey utca 6."
PEST_CO = "24680242-2-13"  # a Pest company (synthetic)
SOMOGY_CO = "13579131-2-14"  # a Somogy company (synthetic)


def invoice(seller_tax: Any, buyer_tax: Any, **kw: Any) -> dict[str, Any]:
    return {
        "invoice_number": "T-0001",
        "seller": {
            "name": "Árpád Teszt Kft.",
            "tax_number": seller_tax,
            "eu_vat_number": kw.get("seller_eu"),
            "address": kw.get("seller_address", PEST),
            "bank_account": "11773016-11111111-00000000",
        },
        "buyer": {
            "name": "Béta Teszt Bt.",
            "tax_number": buyer_tax,
            "eu_vat_number": kw.get("buyer_eu"),
            "address": kw.get("buyer_address", SOMOGY),
        },
        "line_items": [{"description": "Könyvelési díj", "net_amount": 55700}],
    }


def test_crossed_pair_is_swapped() -> None:
    fixed, changed = repair_tax_numbers(invoice(SOMOGY_CO, PEST_CO), TABLE)
    assert changed
    assert fixed["seller"]["tax_number"] == PEST_CO
    assert fixed["buyer"]["tax_number"] == SOMOGY_CO


def test_correct_pair_unchanged() -> None:
    data = invoice(PEST_CO, SOMOGY_CO)
    assert repair_tax_numbers(data, TABLE) == (data, False)


def test_one_side_unknown_postal_unchanged() -> None:
    data = invoice(SOMOGY_CO, PEST_CO, buyer_address="9999 Sehol, Fő utca 1.")
    assert repair_tax_numbers(data, TABLE) == (data, False)


def test_large_taxpayer_unchanged() -> None:
    for large in ("24680242-2-44", "24680242-2-51"):
        data = invoice(SOMOGY_CO, large)
        assert repair_tax_numbers(data, TABLE) == (data, False)


def test_same_county_never_swaps() -> None:
    # both parties in Pest and both codes wrong (14, 17): a swap cannot make them fit
    data = invoice(SOMOGY_CO, "97531869-2-17", buyer_address="2000 Szentendre, Fő tér 2.")
    assert repair_tax_numbers(data, TABLE) == (data, False)


def test_swap_that_does_not_fit_unchanged() -> None:
    # both inconsistent (Pest has 17, Somogy has 13); after a swap Somogy would still have 17
    data = invoice("97531869-2-17", PEST_CO)
    assert repair_tax_numbers(data, TABLE) == (data, False)


def test_non_string_values_no_action() -> None:
    assert county_code(13579131214) is None  # type: ignore[arg-type]
    assert postal_code(["7400 Kaposvár"]) is None  # type: ignore[arg-type]
    data = invoice(13579131214, PEST_CO)
    assert repair_tax_numbers(data, TABLE) == (data, False)
    data = invoice(SOMOGY_CO, PEST_CO, buyer_address=["7400 Kaposvár"])
    assert repair_tax_numbers(data, TABLE) == (data, False)


def test_only_one_side_inconsistent_unchanged() -> None:
    # seller's code fits Somogy, buyer's too: swapping would not make both consistent
    data = invoice(SOMOGY_CO, SOMOGY_CO)
    assert repair_tax_numbers(data, TABLE) == (data, False)


def test_sole_trader_code_plus_20_counts_as_consistent() -> None:
    sole = "24680242-1-33"  # Pest sole trader: 13 + 20
    data = invoice(sole, SOMOGY_CO)
    assert repair_tax_numbers(data, TABLE) == (data, False)
    fixed, changed = repair_tax_numbers(invoice(SOMOGY_CO, sole), TABLE)
    assert changed
    assert fixed["seller"]["tax_number"] == sole


def test_budapest_accepts_41_to_43() -> None:
    assert allowed_codes("1173 Budapest, Pesti út 5.", TABLE) == frozenset({41, 42, 43})
    budapest = "13579131-2-42"  # a Budapest company
    data = invoice(budapest, PEST_CO, buyer_address="1173 Budapest, Pesti út 5.")
    fixed, changed = repair_tax_numbers(data, TABLE)
    assert changed
    assert fixed["seller"]["tax_number"] == PEST_CO
    assert fixed["buyer"]["tax_number"] == budapest


def test_eu_vat_moves_with_its_tax_number() -> None:
    data = invoice(SOMOGY_CO, PEST_CO, seller_eu="HU13579131", buyer_eu="HU24680242")
    fixed, _ = repair_tax_numbers(data, TABLE)
    assert fixed["seller"]["eu_vat_number"] == "HU24680242"
    assert fixed["buyer"]["eu_vat_number"] == "HU13579131"


def test_eu_vat_not_matching_stays() -> None:
    data = invoice(SOMOGY_CO, PEST_CO, seller_eu="HU99999999", buyer_eu=None)
    fixed, changed = repair_tax_numbers(data, TABLE)
    assert changed
    assert fixed["seller"]["eu_vat_number"] == "HU99999999"
    assert fixed["buyer"]["eu_vat_number"] is None


def test_other_fields_untouched() -> None:
    data = invoice(SOMOGY_CO, PEST_CO)
    fixed, _ = repair_tax_numbers(data, TABLE)
    for party in ("seller", "buyer"):
        fixed[party].pop("tax_number")
        fixed[party].pop("eu_vat_number")
    expected = copy.deepcopy(data)
    for party in ("seller", "buyer"):
        expected[party].pop("tax_number")
        expected[party].pop("eu_vat_number")
    assert fixed == expected


def test_input_not_mutated() -> None:
    data = invoice(SOMOGY_CO, PEST_CO, seller_eu="HU13579131")
    before = copy.deepcopy(data)
    repair_tax_numbers(data, TABLE)
    assert data == before


def test_postal_code_is_first_four_digit_token_before_town() -> None:
    assert postal_code("7100 Szekszárd, Fő utca 1234.") == "7100"
    assert postal_code("Fő utca 12.") is None
    assert postal_code("Fő utca 1234.") is None
    assert postal_code(None) is None


def test_county_code_accepts_unhyphenated() -> None:
    assert county_code("24680242 2 13") == 13
    assert county_code("24680242213") == 13


def test_invalid_tax_number_gives_none() -> None:
    assert county_code("12345678-2-13") is None  # wrong check digit
    assert county_code("n/a") is None
    assert county_code(None) is None
    assert county_code("24680242-2-44") is None
    assert county_code("24680242-2-51") is None


def test_repair_output_unparseable_unchanged() -> None:
    raw = "not json"
    assert repair_output(raw, TABLE) == (raw, False)
    assert repair_output(None, TABLE) == (None, False)


def test_repair_output_missing_parties_unchanged() -> None:
    raw = json.dumps({"invoice_number": "X", "seller": None})
    assert repair_output(raw, TABLE) == (raw, False)


def test_repair_output_returns_json_when_repaired() -> None:
    raw = json.dumps(invoice(SOMOGY_CO, PEST_CO), ensure_ascii=False)
    out, changed = repair_output(raw, TABLE)
    assert changed
    assert out is not None
    assert json.loads(out)["seller"]["tax_number"] == PEST_CO
    assert "Árpád" in out  # ensure_ascii=False keeps the accents
