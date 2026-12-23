"""scripts/taxfix_report.py: repair classes, tax swaps and verdicts (hand-built cases)."""

import importlib.util
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "taxfix_report.py"
PEST_CO, SOMOGY_CO, OTHER = "24680242-2-13", "13579131-2-14", "97531869-2-13"


@pytest.fixture(scope="module")
def mod() -> ModuleType:
    spec = importlib.util.spec_from_file_location("taxfix_report", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def inv(seller: str | None, buyer: str | None) -> dict[str, Any]:
    return {"seller": {"tax_number": seller}, "buyer": {"tax_number": buyer}}


GOLD = inv(PEST_CO, SOMOGY_CO)


def test_classify_correct_repair(mod: ModuleType) -> None:
    assert mod.classify(GOLD, inv(SOMOGY_CO, PEST_CO), inv(PEST_CO, SOMOGY_CO)) == "correct_repair"


def test_classify_correct_repair_ignores_formatting(mod: ModuleType) -> None:
    assert (
        mod.classify(GOLD, inv(SOMOGY_CO, PEST_CO), inv("24680242213", SOMOGY_CO))
        == "correct_repair"
    )


def test_classify_wrong_repair(mod: ModuleType) -> None:
    assert mod.classify(GOLD, inv(PEST_CO, SOMOGY_CO), inv(SOMOGY_CO, PEST_CO)) == "wrong_repair"


def test_classify_neutral_repair(mod: ModuleType) -> None:
    assert mod.classify(GOLD, inv(OTHER, PEST_CO), inv(PEST_CO, OTHER)) == "neutral_repair"


def test_classify_unchanged(mod: ModuleType) -> None:
    assert mod.classify(GOLD, inv(SOMOGY_CO, PEST_CO), inv(SOMOGY_CO, PEST_CO)) == "unchanged"
    assert mod.classify(GOLD, None, None) == "unchanged"


def test_tax_swapped(mod: ModuleType) -> None:
    assert mod.tax_swapped(GOLD, inv(SOMOGY_CO, PEST_CO))
    assert mod.tax_swapped(GOLD, inv(PEST_CO, PEST_CO))  # buyer got the seller's number
    assert not mod.tax_swapped(GOLD, inv(PEST_CO, SOMOGY_CO))
    assert not mod.tax_swapped(GOLD, inv(None, None))
    assert not mod.tax_swapped(GOLD, None)


def test_primary_verdict(mod: ModuleType) -> None:
    assert mod.primary_verdict([0.001, 0.02, 0.003]) == "shown"
    assert mod.primary_verdict([0.001, 0.0, 0.003]) == "not shown"
    assert mod.primary_verdict([0.01, 0.02]) == "not shown"  # a seed is missing


def test_control_verdict(mod: ModuleType) -> None:
    assert mod.control_verdict([[-0.01, 0.02], [0.0, 0.0], [0.001, 0.01]]) == "no regression"
    assert mod.control_verdict([[-0.01, 0.02], [-0.02, -0.001]]) == "regression"
    assert mod.control_verdict([[0.0, 0.01], [0.0, 0.02]]) == "incomplete"  # a seed is missing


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
        gold_row(PEST_CO, "2000 Szentendre, Fő u. 1.", SOMOGY_CO, "7400 Kaposvár, Fő u. 2."),
        gold_row(
            PEST_CO, "2000 Szentendre, Fő u. 1.", None, "7400 Kaposvár, Fő u. 2."
        ),  # private buyer
        gold_row(
            PEST_CO, "2000 Szentendre, Fő u. 1.", OTHER, "2000 Szentendre, Fő u. 3."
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


def test_cli_survives_a_non_utf8_console(tmp_path: Path) -> None:
    import os
    import subprocess
    import sys

    env = {**os.environ, "PYTHONIOENCODING": "cp1250"}
    cmd = [sys.executable, str(SCRIPT), "--run", "none", "--out-dir", str(tmp_path)]
    done = subprocess.run(cmd, env=env, capture_output=True, check=False)
    assert done.returncode == 0, done.stderr[-500:]
    assert "→" in (tmp_path / "summary.md").read_text(encoding="utf-8")
