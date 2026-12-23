"""Postal code -> NAV county code (the last two digits of a company's tax number).

Built by scripts/build_postal_county.py from the Magyar Posta postcode table (postal code ->
settlement) and a Wikidata query (settlement -> county), joined on the settlement name, which is
unique in Hungary. Budapest postal codes map to 41 (any of the three Budapest directorates,
41-43, is accepted by the repair rule). See docs/superpowers/specs/2026-12-23-taxfix-design.md.
"""

from __future__ import annotations

import json
import unicodedata
from collections.abc import Iterable, Mapping
from functools import cache
from importlib import resources

# NAV territorial codes of the 19 counties (NAV Online Számla, tax number "megyekód").
NAV_COUNTY_CODES: dict[str, int] = {
    "Baranya": 2,
    "Bács-Kiskun": 3,
    "Békés": 4,
    "Borsod-Abaúj-Zemplén": 5,
    "Csongrád-Csanád": 6,
    "Fejér": 7,
    "Győr-Moson-Sopron": 8,
    "Hajdú-Bihar": 9,
    "Heves": 10,
    "Komárom-Esztergom": 11,
    "Nógrád": 12,
    "Pest": 13,
    "Somogy": 14,
    "Szabolcs-Szatmár-Bereg": 15,
    "Jász-Nagykun-Szolnok": 16,
    "Tolna": 17,
    "Vas": 18,
    "Veszprém": 19,
    "Zala": 20,
}
BUDAPEST_CODE = 41


def _nfc(text: str) -> str:
    return unicodedata.normalize("NFC", text.strip())


def join_postal_counties(
    postal_rows: Iterable[tuple[str, str]], settlement_county: Mapping[str, str]
) -> tuple[dict[str, int], list[str]]:
    """Postal code -> NAV county code, and the settlements no county was found for.

    `settlement_county` maps a settlement name to its county name (without " megye").
    A postal code that would map to two counties is an error: the repair rule needs one answer.
    """
    counties = {_nfc(k): v for k, v in settlement_county.items()}
    table: dict[str, int] = {}
    missing: set[str] = set()
    for code, settlement in postal_rows:
        name = _nfc(settlement)
        if name.startswith("Budapest"):
            county = BUDAPEST_CODE
        elif name in counties:
            county = NAV_COUNTY_CODES[counties[name]]
        else:
            missing.add(name)
            continue
        if table.setdefault(code, county) != county:
            raise ValueError(f"postal code {code} maps to counties {table[code]} and {county}")
    return dict(sorted(table.items())), sorted(missing)


@cache
def load_postal_counties() -> dict[str, int]:
    """The committed table (src/hu_invoice/resources/postal_county.json)."""
    text = resources.files("hu_invoice").joinpath("resources/postal_county.json").read_text("utf-8")
    table: dict[str, int] = json.loads(text)["postal_county"]
    return table
