"""gen-records CLI: writes valid JSONL plus a manifest, reproducibly."""

import json
from pathlib import Path

from typer.testing import CliRunner

from hu_invoice.generator.cli import app
from hu_invoice.schema import Invoice

CONFIG = str(Path(__file__).parents[1] / "configs" / "generation.yaml")
runner = CliRunner()


def _run(out: Path, *extra: str) -> None:
    result = runner.invoke(
        app, ["gen-records", "--config", CONFIG, "-n", "50", "--out", str(out), *extra]
    )
    assert result.exit_code == 0, result.output


def test_writes_one_valid_invoice_per_line(tmp_path: Path) -> None:
    out = tmp_path / "records.jsonl"
    _run(out)
    lines = out.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 50
    first = json.loads(lines[0])
    assert first["id"] == "rec-000000"
    Invoice.model_validate(first["invoice"])


def test_hungarian_accents_are_written_unescaped(tmp_path: Path) -> None:
    out = tmp_path / "records.jsonl"
    _run(out)
    text = out.read_text(encoding="utf-8")
    assert "\\u00" not in text
    assert any(c in text for c in "áéőű")


def test_manifest_records_count_seed_and_config_hash(tmp_path: Path) -> None:
    out = tmp_path / "records.jsonl"
    _run(out)
    manifest = json.loads((tmp_path / "MANIFEST.json").read_text(encoding="utf-8"))
    assert manifest["n"] == 50
    assert manifest["seed"] == 20261208
    assert len(manifest["config_sha256"]) == 64
    assert len(manifest["generator_sha256"]) == 64
    assert manifest["validator_failures"] == 0
    assert sum(manifest["scenarios"].values()) == 50


def test_same_command_gives_identical_bytes(tmp_path: Path) -> None:
    a, b = tmp_path / "a" / "r.jsonl", tmp_path / "b" / "r.jsonl"
    _run(a)
    _run(b)
    assert a.read_bytes() == b.read_bytes()


def test_seed_override_changes_records_and_is_logged(tmp_path: Path) -> None:
    a, b = tmp_path / "a" / "r.jsonl", tmp_path / "b" / "r.jsonl"
    _run(a)
    _run(b, "--seed", "7")
    assert a.read_bytes() != b.read_bytes()
    assert json.loads((b.parent / "MANIFEST.json").read_text(encoding="utf-8"))["seed"] == 7


def test_render_samples_writes_twenty_texts_covering_every_template(tmp_path: Path) -> None:
    result = runner.invoke(app, ["render-samples", "--config", CONFIG, "--out", str(tmp_path)])
    assert result.exit_code == 0, result.output
    rows = [json.loads(s) for s in (tmp_path / "samples.jsonl").read_text("utf-8").splitlines()]
    assert len(rows) == 20
    assert len(list(tmp_path.glob("sample_*.txt"))) == 20
    assert len({r["template_id"] for r in rows}) == 17
    assert len({r["id"] for r in rows}) == 20
    assert {r["invoice"]["invoice_type"] for r in rows} == {
        "normal",
        "storno",
        "modifying",
        "advance",
    }
