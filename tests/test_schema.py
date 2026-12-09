"""Schema contract: what the models accept, reject, and how they serialize."""

import json
from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from pydantic import ValidationError
from pydantic_core import PydanticSerializationError

from hu_invoice.schema import Invoice, LineItem


def test_valid_invoice_parses_with_decimal_money_and_dates(invoice_data: dict[str, Any]) -> None:
    inv = Invoice.model_validate(invoice_data)
    assert inv.total_gross == Decimal("90600")
    assert isinstance(inv.total_gross, Decimal)
    assert isinstance(inv.line_items[0].quantity, Decimal)
    assert inv.issue_date == date(2026, 3, 2)


def test_unknown_field_is_rejected(invoice_data: dict[str, Any]) -> None:
    invoice_data["discount"] = 0
    with pytest.raises(ValidationError):
        Invoice.model_validate(invoice_data)


def test_unknown_field_in_nested_party_is_rejected(invoice_data: dict[str, Any]) -> None:
    invoice_data["seller"]["phone"] = "+36 1 234 5678"
    with pytest.raises(ValidationError):
        Invoice.model_validate(invoice_data)


@pytest.mark.parametrize(
    "code",
    ["27", "18", "5", "0", "AAM", "TAM", "KBAET", "KBAUK", "EAM", "NAM",
     "ATK", "EUFAD37", "EUFADE", "EUE", "HO", "FAD"],
)  # fmt: skip
def test_every_nav_vat_code_is_accepted(invoice_data: dict[str, Any], code: str) -> None:
    invoice_data["line_items"][0]["vat_rate"] = code
    assert Invoice.model_validate(invoice_data).line_items[0].vat_rate == code


@pytest.mark.parametrize("code", ["EU", "27%", "20", "aam", ""])
def test_non_nav_vat_code_is_rejected(invoice_data: dict[str, Any], code: str) -> None:
    invoice_data["line_items"][0]["vat_rate"] = code
    with pytest.raises(ValidationError):
        Invoice.model_validate(invoice_data)


@pytest.mark.parametrize(
    ("path", "value"),
    [
        (("invoice_type",), "credit_note"),
        (("currency",), "GBP"),
        (("payment_method",), "cheque"),
    ],
)
def test_values_outside_closed_sets_are_rejected(
    invoice_data: dict[str, Any], path: tuple[str, ...], value: str
) -> None:
    invoice_data[path[0]] = value
    with pytest.raises(ValidationError):
        Invoice.model_validate(invoice_data)


def test_optional_fields_accept_null(invoice_data: dict[str, Any]) -> None:
    invoice_data["delivery_date"] = None
    invoice_data["due_date"] = None
    invoice_data["payment_method"] = None
    invoice_data["seller"] = {
        "name": "Nagy Péter e.v.",
        "tax_number": None,
        "eu_vat_number": None,
        "address": None,
        "bank_account": None,
    }
    item = invoice_data["line_items"][0]
    item["unit"] = None
    item["vat_amount"] = None
    item["gross_amount"] = None
    inv = Invoice.model_validate(invoice_data)
    assert inv.due_date is None
    assert inv.seller.tax_number is None
    assert inv.line_items[0].vat_amount is None


def test_required_field_missing_is_rejected(invoice_data: dict[str, Any]) -> None:
    del invoice_data["invoice_number"]
    with pytest.raises(ValidationError):
        Invoice.model_validate(invoice_data)


def test_boolean_is_not_accepted_as_money(invoice_data: dict[str, Any]) -> None:
    invoice_data["total_net"] = True
    with pytest.raises(ValidationError):
        Invoice.model_validate(invoice_data)


# ---------------------------------------------------------------- JSON output


def test_money_serializes_as_json_numbers_not_strings(invoice_data: dict[str, Any]) -> None:
    out = json.loads(Invoice.model_validate(invoice_data).model_dump_json())
    assert out["total_gross"] == 90600
    assert not isinstance(out["total_gross"], str)
    assert not isinstance(out["line_items"][0]["unit_price_net"], str)


def test_whole_amounts_serialize_without_decimal_point(invoice_data: dict[str, Any]) -> None:
    raw = Invoice.model_validate(invoice_data).model_dump_json()
    assert '"total_net":80000,' in raw
    assert ".0," not in raw and ".0}" not in raw


def test_fractional_amounts_serialize_exactly(invoice_data: dict[str, Any]) -> None:
    invoice_data["currency"] = "EUR"
    invoice_data["total_gross"] = "1234567.89"
    invoice_data["line_items"][0]["quantity"] = "0.5"
    raw = Invoice.model_validate(invoice_data).model_dump_json()
    assert '"total_gross":1234567.89' in raw
    assert '"quantity":0.5' in raw


def test_json_round_trip_preserves_exact_decimals(invoice_data: dict[str, Any]) -> None:
    # 0.1 + 0.2 is the classic float trap; Decimal values must survive JSON unchanged.
    invoice_data["total_vat"] = "0.3"
    invoice_data["total_net"] = "9999999.99"
    original = Invoice.model_validate(invoice_data)
    restored = Invoice.model_validate_json(original.model_dump_json())
    assert restored.total_vat == Decimal("0.3")
    assert restored.total_net == Decimal("9999999.99")
    assert restored == original


def test_negative_amounts_round_trip_for_storno(invoice_data: dict[str, Any]) -> None:
    invoice_data["invoice_type"] = "storno"
    invoice_data["total_gross"] = "-90600"
    restored = Invoice.model_validate_json(Invoice.model_validate(invoice_data).model_dump_json())
    assert restored.total_gross == Decimal("-90600")


def test_dates_serialize_as_iso(invoice_data: dict[str, Any]) -> None:
    out = json.loads(Invoice.model_validate(invoice_data).model_dump_json())
    assert out["issue_date"] == "2026-03-02"


def test_hungarian_characters_survive_round_trip(invoice_data: dict[str, Any]) -> None:
    restored = Invoice.model_validate_json(Invoice.model_validate(invoice_data).model_dump_json())
    assert restored.seller.name == "Példa Szoftver Kft."


# ---------------------------------------------------------------- JSON schema
# The JSON schema drives constrained decoding (vLLM), so money must be a plain number there.


def test_json_schema_types_money_as_number_only() -> None:
    props = Invoice.model_json_schema()["properties"]
    assert props["total_gross"] == {"title": "Total Gross", "type": "number"}


def test_json_schema_types_optional_money_as_number_or_null() -> None:
    item = LineItem.model_json_schema()["properties"]["vat_amount"]
    assert item["anyOf"] == [{"type": "number"}, {"type": "null"}]


# ---------------------------------------------------------------- precision guard


def test_money_too_precise_for_a_json_float_is_refused(invoice_data: dict[str, Any]) -> None:
    # 19 significant digits: float() would silently round it, changing the gold label.
    invoice_data["line_items"][0]["quantity"] = "1234567.123456789012"
    inv = Invoice.model_validate(invoice_data)
    with pytest.raises(PydanticSerializationError, match="precision"):
        inv.model_dump_json()


def test_money_at_invoice_precision_still_serializes(invoice_data: dict[str, Any]) -> None:
    invoice_data["total_net"] = "123456789012.34"  # 14 significant digits
    raw = Invoice.model_validate(invoice_data).model_dump_json()
    assert '"total_net":123456789012.34,' in raw
