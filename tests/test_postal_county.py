"""Postal code -> NAV county table (src/hu_invoice/postal_county.py)."""

import unicodedata

import pytest

from hu_invoice.generator import vocab
from hu_invoice.postal_county import NAV_COUNTY_CODES, join_postal_counties, load_postal_counties


def test_nav_codes_cover_19_counties() -> None:
    assert len(NAV_COUNTY_CODES) == 19
    assert sorted(NAV_COUNTY_CODES.values()) == list(range(2, 21))
    assert NAV_COUNTY_CODES["Pest"] == 13
    assert NAV_COUNTY_CODES["Somogy"] == 14
    assert NAV_COUNTY_CODES["Tolna"] == 17


def test_join_maps_postal_to_county() -> None:
    table, missing = join_postal_counties(
        [("2000", "Szentendre"), ("7400", "Kaposvár"), ("1173", "Budapest")],
        {"Szentendre": "Pest", "Kaposvár": "Somogy"},
    )
    assert table == {"2000": 13, "7400": 14, "1173": 41}
    assert missing == []


def test_join_reports_missing() -> None:
    table, missing = join_postal_counties(
        [("2000", "Szentendre"), ("9999", "Sehollakó")], {"Szentendre": "Pest"}
    )
    assert table == {"2000": 13}
    assert missing == ["Sehollakó"]


def test_join_rejects_ambiguous_postal_code() -> None:
    with pytest.raises(ValueError, match="2000"):
        join_postal_counties(
            [("2000", "Szentendre"), ("2000", "Kaposvár")],
            {"Szentendre": "Pest", "Kaposvár": "Somogy"},
        )


def test_join_normalizes_unicode() -> None:
    nfd = unicodedata.normalize("NFD", "Kaposvár")
    table, missing = join_postal_counties([("7400", nfd)], {"Kaposvár": "Somogy"})
    assert table == {"7400": 14}
    assert missing == []


def test_load_postal_counties_matches_generator_towns() -> None:
    table = load_postal_counties()
    assert len(table) > 2500
    codes = [(town, code) for town in vocab.TOWNS for code in town.postal_codes]
    listed = [(town, code) for town, code in codes if code in table]
    # The generator also uses 6001 (Kecskemét), which the Posta table does not list.
    assert [code for _, code in codes if code not in table] == ["6001"]
    for town, code in listed:
        assert table[code] == town.county_code, (town.name, code)
