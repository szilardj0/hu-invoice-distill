"""scripts/apply_taxfix.py: repaired sibling runs."""

import hashlib
import importlib.util
import json
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from hu_invoice.evaluate import parse_output

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "apply_taxfix.py"
TABLE = {"2000": 13, "7400": 14}
PEST_CO, SOMOGY_CO = "24680242-2-13", "13579131-2-14"


@pytest.fixture(scope="module")
def mod() -> ModuleType:
    spec = importlib.util.spec_from_file_location("apply_taxfix", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def pred(seller_tax: str, buyer_tax: str) -> str:
    data: dict[str, Any] = {
        "seller": {
            "name": "Árpád",
            "tax_number": seller_tax,
            "address": "2000 Szentendre, Fő u. 1.",
        },
        "buyer": {"name": "Béta", "tax_number": buyer_tax, "address": "7400 Kaposvár, Fő u. 2."},
        "total_gross": 70739,
    }
    return json.dumps(data, ensure_ascii=False)


@pytest.fixture
def run_dir(tmp_path: Path) -> Path:
    data = tmp_path / "test_x.jsonl"
    data.write_text('{"id": "a"}\n{"id": "b"}\n', encoding="utf-8")
    run = tmp_path / "results" / "r1"
    run.mkdir(parents=True)
    rows = [
        {"id": "a", "output": pred(SOMOGY_CO, PEST_CO)},
        {"id": "b", "output": pred(PEST_CO, SOMOGY_CO)},
    ]
    lines = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows)
    (run / "predictions_test_x.jsonl").write_text(lines, encoding="utf-8")
    record = {
        "model": {"model": "m"},
        "data": data.as_posix(),
        "data_sha256": hashlib.sha256(data.read_bytes()).hexdigest(),
        "items": 2,
        "completed": 2,
        "stopped_early": False,
    }
    (run / "run_test_x.json").write_text(json.dumps(record), encoding="utf-8")
    return run


def read(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def test_apply_writes_sibling_run(mod: ModuleType, run_dir: Path) -> None:
    out = run_dir.parent / "r1_taxfix"
    repaired = mod.apply_run(run_dir, out, ["test_x"], TABLE)
    assert repaired == {"test_x": ["a"]}
    assert (out / "predictions_test_x.jsonl").exists()
    assert (out / "run_test_x.json").exists()


def test_apply_only_changes_tax_fields(mod: ModuleType, run_dir: Path) -> None:
    out = run_dir.parent / "r1_taxfix"
    mod.apply_run(run_dir, out, ["test_x"], TABLE)
    before, after = (
        read(run_dir / "predictions_test_x.jsonl"),
        read(out / "predictions_test_x.jsonl"),
    )
    assert after[1] == before[1]  # untouched row kept as it was
    a0, b0 = parse_output(after[0]["output"]).data, parse_output(before[0]["output"]).data
    assert a0 is not None and b0 is not None
    assert a0["seller"]["tax_number"] == PEST_CO and a0["buyer"]["tax_number"] == SOMOGY_CO
    for d in (a0, b0):
        d["seller"].pop("tax_number")
        d["buyer"].pop("tax_number")
    assert a0 == b0


def test_run_file_records_postprocess(mod: ModuleType, run_dir: Path) -> None:
    out = run_dir.parent / "r1_taxfix"
    mod.apply_run(run_dir, out, ["test_x"], TABLE)
    record = json.loads((out / "run_test_x.json").read_text(encoding="utf-8"))
    source = json.loads((run_dir / "run_test_x.json").read_text(encoding="utf-8"))
    post = record.pop("postprocess")
    assert record == source
    assert post["name"] == "taxfix"
    assert post["source_run"] == "r1"
    assert post["repaired_ids"] == ["a"]
    assert len(post["table_sha256"]) == 64


def test_apply_is_idempotent(mod: ModuleType, run_dir: Path) -> None:
    out = run_dir.parent / "r1_taxfix"
    mod.apply_run(run_dir, out, ["test_x"], TABLE)
    again = run_dir.parent / "r1_taxfix_taxfix"
    assert mod.apply_run(out, again, ["test_x"], TABLE) == {"test_x": []}
    assert read(again / "predictions_test_x.jsonl") == read(out / "predictions_test_x.jsonl")


def test_cli_defaults_to_every_set(mod: ModuleType, run_dir: Path) -> None:
    from typer.testing import CliRunner

    result = CliRunner().invoke(
        mod.app, ["--run-id", "r1", "--results", str(run_dir.parent)], catch_exceptions=False
    )
    assert result.exit_code == 0
    assert (run_dir.parent / "r1_taxfix" / "predictions_test_x.jsonl").exists()
