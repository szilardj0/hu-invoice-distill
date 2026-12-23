"""scripts/taxfix_report.py: repair classes, tax swaps and verdicts (hand-built cases)."""

import importlib.util
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "taxfix_report.py"
GAL, BALAZS, OTHER = "15183376-2-13", "31053114-2-14", "10331574-2-13"


@pytest.fixture(scope="module")
def mod() -> ModuleType:
    spec = importlib.util.spec_from_file_location("taxfix_report", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def inv(seller: str | None, buyer: str | None) -> dict[str, Any]:
    return {"seller": {"tax_number": seller}, "buyer": {"tax_number": buyer}}


GOLD = inv(GAL, BALAZS)


def test_classify_correct_repair(mod: ModuleType) -> None:
    assert mod.classify(GOLD, inv(BALAZS, GAL), inv(GAL, BALAZS)) == "correct_repair"


def test_classify_correct_repair_ignores_formatting(mod: ModuleType) -> None:
    assert mod.classify(GOLD, inv(BALAZS, GAL), inv("15183376213", BALAZS)) == "correct_repair"


def test_classify_wrong_repair(mod: ModuleType) -> None:
    assert mod.classify(GOLD, inv(GAL, BALAZS), inv(BALAZS, GAL)) == "wrong_repair"


def test_classify_neutral_repair(mod: ModuleType) -> None:
    assert mod.classify(GOLD, inv(OTHER, GAL), inv(GAL, OTHER)) == "neutral_repair"


def test_classify_unchanged(mod: ModuleType) -> None:
    assert mod.classify(GOLD, inv(BALAZS, GAL), inv(BALAZS, GAL)) == "unchanged"
    assert mod.classify(GOLD, None, None) == "unchanged"


def test_tax_swapped(mod: ModuleType) -> None:
    assert mod.tax_swapped(GOLD, inv(BALAZS, GAL))
    assert mod.tax_swapped(GOLD, inv(GAL, GAL))  # buyer got the seller's number
    assert not mod.tax_swapped(GOLD, inv(GAL, BALAZS))
    assert not mod.tax_swapped(GOLD, inv(None, None))
    assert not mod.tax_swapped(GOLD, None)


def test_primary_verdict(mod: ModuleType) -> None:
    assert mod.primary_verdict([0.001, 0.02, 0.003]) == "shown"
    assert mod.primary_verdict([0.001, 0.0, 0.003]) == "not shown"
    assert mod.primary_verdict([0.01, 0.02]) == "not shown"  # a seed is missing


def test_control_verdict(mod: ModuleType) -> None:
    assert mod.control_verdict([[-0.01, 0.02], [0.0, 0.0], [0.001, 0.01]]) == "no regression"
    assert mod.control_verdict([[-0.01, 0.02], [-0.02, -0.001]]) == "regression"


def gold_row(seller_tax: str, seller_addr: str, buyer_tax: Any, buyer_addr: str) -> dict[str, Any]:
    return {
        "invoice": {
            "seller": {"tax_number": seller_tax, "eu_vat_number": None, "address": seller_addr},
            "buyer": {"tax_number": buyer_tax, "eu_vat_number": None, "address": buyer_addr},
        }
    }


def test_gold_check_counts_firing_and_recovery(mod: ModuleType) -> None:
    table = {"2000": 13, "7400": 14}
    rows = [
        gold_row(GAL, "2000 Szentendre, Fő u. 1.", BALAZS, "7400 Kaposvár, Fő u. 2."),
        gold_row(
            GAL, "2000 Szentendre, Fő u. 1.", None, "7400 Kaposvár, Fő u. 2."
        ),  # private buyer
        gold_row(
            GAL, "2000 Szentendre, Fő u. 1.", OTHER, "2000 Szentendre, Fő u. 3."
        ),  # same county
    ]
    assert mod.gold_check(rows, table) == {
        "n": 3,
        "fired_on_gold": 0,
        "crossable": 2,
        "repaired_after_crossing": 1,
        "repaired_wrongly_after_crossing": 0,
    }


def test_addresses_crossed(mod: ModuleType) -> None:
    gold = {
        "seller": {"address": "1173 Budapest, Fő u. 1."},
        "buyer": {"address": "9700 Szombathely, Fő u. 2."},
    }
    crossed = {
        "seller": {"address": "9700 Szombathely, Fő u. 2."},
        "buyer": {"address": "1173 Budapest, Fő u. 1."},
    }
    assert mod.addresses_crossed(gold, crossed)
    assert not mod.addresses_crossed(gold, gold)
    assert not mod.addresses_crossed(gold, None)
