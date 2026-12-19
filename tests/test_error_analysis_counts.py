"""scripts/error_analysis.py: per-group VAT-rate line counts and swap categories (hand-made)."""

import copy
import importlib.util
import json
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "error_analysis.py"

PARTY = {
    "eu_vat_number": None,
    "address": None,
    "bank_account": None,
}
GOLD: dict[str, Any] = {
    "invoice_number": "A-1",
    "invoice_type": "normal",
    "issue_date": "2026-01-02",
    "delivery_date": "2026-01-02",
    "due_date": "2026-01-10",
    "payment_method": "bank_transfer",
    "currency": "HUF",
    "seller": {"name": "Eladó Kft.", "tax_number": "12345678-1-42", **PARTY},
    "buyer": {"name": "Vevő Zrt.", "tax_number": "87654321-2-13", **PARTY},
    "line_items": [
        {
            "description": f"Tétel {i}",
            "quantity": 1,
            "unit": "db",
            "unit_price_net": 100,
            "vat_rate": "27",
            "net_amount": 100,
            "vat_amount": 27,
            "gross_amount": 127,
        }
        for i in range(2)
    ],
    "total_net": 200,
    "total_vat": 54,
    "total_gross": 254,
}


@pytest.fixture(scope="module")
def mod() -> ModuleType:
    spec = importlib.util.spec_from_file_location("error_analysis", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def row(scanned: bool | None) -> dict[str, Any]:
    out: dict[str, Any] = {"invoice": GOLD}
    if scanned is not None:
        out["scanned"] = scanned
    return out


def test_group_of(mod: ModuleType) -> None:
    assert mod.group_of(row(True)) == "scanned"
    assert mod.group_of(row(False)) == "pdf"
    assert mod.group_of(row(None)) is None


def test_vat_rate_line_mismatches_counts_lines(mod: ModuleType) -> None:
    pred = copy.deepcopy(GOLD)
    assert mod.vat_rate_line_mismatches(row(True), json.dumps(pred)) == (0, 2)
    pred["line_items"][1]["vat_rate"] = "AAM"
    assert mod.vat_rate_line_mismatches(row(True), json.dumps(pred)) == (1, 2)


def test_by_group_counts_swaps_and_vat(mod: ModuleType) -> None:
    swapped = copy.deepcopy(GOLD)
    swapped["seller"], swapped["buyer"] = GOLD["buyer"], GOLD["seller"]
    for item in swapped["line_items"]:
        item["vat_rate"] = "AAM"
    rows = {"a": row(True), "b": row(False), "c": row(True)}
    preds = {"a": json.dumps(swapped), "b": json.dumps(GOLD), "c": json.dumps(GOLD)}
    failed = {
        i: mod.categorize(rows[i], preds[i]) for i in rows if mod.categorize(rows[i], preds[i])
    }
    assert set(failed) == {"a"}
    out = mod.by_group(rows, preds, failed)
    assert out["scanned"]["invoices"] == 2 and out["scanned"]["failed"] == 1
    assert out["scanned"]["categories"]["seller and buyer swapped"] == 1
    assert out["scanned"]["categories"]["VAT percentage read as an exemption code"] == 1
    assert out["scanned"]["vat_rate_line_mismatches"] == 2
    assert out["scanned"]["gold_lines"] == 4
    assert out["pdf"] == {
        "invoices": 1,
        "failed": 0,
        "categories": {},
        "vat_rate_line_mismatches": 0,
        "gold_lines": 2,
    }
