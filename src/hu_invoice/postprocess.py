"""Tax-number repair: swap crossed seller/buyer tax numbers using the NAV county code.

A Hungarian tax number ends in the territorial code of the tax authority, which follows the
registered seat: 02-20 for the counties, +20 for sole traders, 41-43 for Budapest, 44 and 51 for
large taxpayers. When the two-column party block is flattened into text, models often give each
party the other's tax number while the names and addresses are right. If both tax numbers
contradict their own party's address and both fit after a swap, swap them; otherwise change
nothing. See docs/superpowers/specs/2026-12-23-taxfix-design.md.
"""

from __future__ import annotations

import copy
import json
import re
from collections.abc import Mapping
from typing import Any

from hu_invoice.evaluate import parse_output
from hu_invoice.normalize import normalize_tax_number
from hu_invoice.validators import is_valid_tax_number

BUDAPEST_CODES = frozenset({41, 42, 43})
NO_COUNTY_CODES = frozenset({44, 51})  # large-taxpayer directorates: the seat is not encoded
_POSTAL = re.compile(r"(?<!\d)(\d{4})(?!\d)\s*(?=[^\W\d_])")


def postal_code(address: str | None) -> str | None:
    """The first 4-digit number in the address that is followed by a word (the town)."""
    if not isinstance(address, str):
        return None
    match = _POSTAL.search(address)
    return match.group(1) if match else None


def allowed_codes(address: str | None, table: Mapping[str, int]) -> frozenset[int] | None:
    """The tax-number county codes a party at this address may have; None if unknown."""
    code = postal_code(address)
    if code is None:
        return None
    if code.startswith("1"):
        return BUDAPEST_CODES
    county = table.get(code)
    return None if county is None else frozenset({county, county + 20})


def county_code(tax_number: str | None) -> int | None:
    """The county code of a format-valid tax number; None if invalid or a large-taxpayer code."""
    if not isinstance(tax_number, str) or not is_valid_tax_number(tax_number):
        return None
    code = int(normalize_tax_number(tax_number)[-2:])
    return None if code in NO_COUNTY_CODES else code


def _torzsszam(tax_number: Any) -> str | None:
    try:
        return normalize_tax_number(str(tax_number))[:8]
    except ValueError:
        return None


def _eu_digits(value: Any) -> str | None:
    return re.sub(r"\D", "", value) if isinstance(value, str) else None


def repair_tax_numbers(
    data: dict[str, Any], table: Mapping[str, int]
) -> tuple[dict[str, Any], bool]:
    """A copy of `data` with the tax numbers swapped if the rule fires, and whether it did."""
    seller, buyer = data.get("seller"), data.get("buyer")
    if not isinstance(seller, dict) or not isinstance(buyer, dict):
        return data, False
    s_allowed, b_allowed = (
        allowed_codes(seller.get("address"), table),
        allowed_codes(buyer.get("address"), table),
    )
    s_code, b_code = county_code(seller.get("tax_number")), county_code(buyer.get("tax_number"))
    if s_allowed is None or b_allowed is None or s_code is None or b_code is None:
        return data, False
    crossed = s_code not in s_allowed and b_code not in b_allowed
    if not (crossed and s_code in b_allowed and b_code in s_allowed):
        return data, False
    fixed = copy.deepcopy(data)
    fs, fb = fixed["seller"], fixed["buyer"]
    fs["tax_number"], fb["tax_number"] = buyer.get("tax_number"), seller.get("tax_number")
    # EU VAT numbers move too, but only if every one present carries its own party's tax number.
    pairs = [(seller.get("eu_vat_number"), seller.get("tax_number"))]
    pairs.append((buyer.get("eu_vat_number"), buyer.get("tax_number")))
    present = [(eu, tax) for eu, tax in pairs if eu]
    if present and all(_eu_digits(eu) == _torzsszam(tax) for eu, tax in present):
        fs["eu_vat_number"], fb["eu_vat_number"] = (
            buyer.get("eu_vat_number"),
            seller.get("eu_vat_number"),
        )
    return fixed, True


def repair_output(raw: str | None, table: Mapping[str, int]) -> tuple[str | None, bool]:
    """A model's raw output with the repair applied; the same string when nothing changed."""
    data = parse_output(raw).data
    if data is None:
        return raw, False
    fixed, changed = repair_tax_numbers(data, table)
    if not changed:
        return raw, False
    return json.dumps(fixed, ensure_ascii=False), True
