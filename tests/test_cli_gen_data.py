"""gen-data and check-leakage CLIs on a small synthetic record pool."""

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest
import yaml
from typer.testing import CliRunner

import hu_invoice.generator.cli as cli
from hu_invoice.config import GenerationConfig, load_config
from hu_invoice.generator.cli import app
from hu_invoice.generator.io import write_jsonl
from hu_invoice.generator.records import generate_records
from hu_invoice.train import check_leakage_manifest

ROOT = Path(__file__).parents[1]
runner = CliRunner()


def _read(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


@pytest.fixture
def setup(tmp_path: Path) -> Path:
    """60 records, teacher renders for two of them, and a config pointing at both."""
    gen = load_config(ROOT / "configs" / "generation.yaml", GenerationConfig)
    records = list(generate_records(gen, 60))
    rec_path = tmp_path / "raw" / "records.jsonl"
    write_jsonl(rec_path, (r.to_json_dict() for r in records))
    renders = tmp_path / "renders" / "renders.jsonl"
    write_jsonl(
        renders,
        [
            {
                "id": r.record_id,
                "attempt": 0,
                "style": "email",
                "number_style": "space_comma",
                "date_style": "long",
                "text": f"Kedves Partnerünk! Számla {r.invoice.invoice_number}\n",
            }
            for r in records[:2]
        ],
    )
    sha = hashlib.sha256(rec_path.read_bytes()).hexdigest()
    (renders.parent / "MANIFEST.json").write_text(json.dumps({"records_sha256": sha}))
    cfg = yaml.safe_load((ROOT / "configs" / "data.yaml").read_text(encoding="utf-8"))
    cfg.update(
        records=str(rec_path),
        teacher_renders=str(renders),
        noise_config=str(ROOT / "configs" / "noise.yaml"),
        val_size=8,
        test_size=10,
        out_dir=str(tmp_path / "data"),
    )
    cfg["leakage"]["extra_test_sets"] = [str(tmp_path / "missing.jsonl")]
    path = tmp_path / "data.yaml"
    path.write_text(yaml.safe_dump(cfg, allow_unicode=True), encoding="utf-8")
    return path


def _gen(config: Path, *extra: str) -> Any:
    return runner.invoke(app, ["gen-data", "--config", str(config), *extra])


def _check(config: Path) -> Any:
    return runner.invoke(app, ["check-leakage", "--config", str(config)])


def test_gen_data_writes_disjoint_splits_and_manifest(setup: Path) -> None:
    result = _gen(setup)
    assert result.exit_code == 0, result.output
    data = setup.parent / "data"
    rows = {s: _read(data / s / f"{s}.jsonl") for s in ("train", "val", "test")}
    assert {s: len(r) for s, r in rows.items()} == {"train": 42, "val": 8, "test": 10}
    ids = [r["record_id"] for split in rows.values() for r in split]
    assert len(ids) == len(set(ids)) == 60
    assert sum(r["source"] == "teacher" for split in rows.values() for r in split) == 2
    assert not any(r["unseen_layout"] for r in rows["train"] + rows["val"])
    manifest = json.loads((data / "MANIFEST_splits.json").read_text(encoding="utf-8"))
    assert manifest["splits"]["train"]["n"] == 42
    assert manifest["teacher_renders_sha256"] is not None


def test_gen_data_is_reproducible_and_seed_changes_it(setup: Path) -> None:
    data = setup.parent / "data"
    _gen(setup)
    first = (data / "test" / "test.jsonl").read_bytes()
    _gen(setup)
    assert (data / "test" / "test.jsonl").read_bytes() == first
    _gen(setup, "--seed", "7")
    assert (data / "test" / "test.jsonl").read_bytes() != first


def test_gen_data_without_teacher_renders(setup: Path) -> None:
    (setup.parent / "renders" / "renders.jsonl").unlink()
    result = _gen(setup)
    assert result.exit_code == 0, result.output
    assert "every sample is a template render" in result.output
    manifest = json.loads((setup.parent / "data" / "MANIFEST_splits.json").read_text())
    assert manifest["teacher_renders_sha256"] is None


def test_gen_data_rejects_renders_of_other_records(setup: Path) -> None:
    (setup.parent / "renders" / "MANIFEST.json").write_text(json.dumps({"records_sha256": "x"}))
    result = _gen(setup)
    assert result.exit_code != 0
    assert "different" in result.output


def test_gen_data_stops_on_a_template_render_missing_a_value(
    setup: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cli, "missing_values", lambda inv, text: ["seller.tax_number"])
    result = _gen(setup)
    assert result.exit_code != 0
    assert "seller.tax_number" in result.output


def test_check_leakage_passes_on_clean_splits(setup: Path) -> None:
    _gen(setup)
    result = _check(setup)
    assert result.exit_code == 0, result.output
    assert "Skipping" in result.output  # the missing extra test set
    report = json.loads((setup.parent / "data" / "MANIFEST_leakage.json").read_text())
    assert report["passed"] is True
    assert report["test_sets"]["test"]["over_threshold"] == 0
    # Training checks that it uses the very train file this check saw.
    train = setup.parent / "data" / "train" / "train.jsonl"
    assert check_leakage_manifest(setup.parent / "data" / "MANIFEST_leakage.json", train)


def test_check_leakage_fails_on_a_copied_training_item(setup: Path) -> None:
    _gen(setup)
    data = setup.parent / "data"
    train = _read(data / "train" / "train.jsonl")
    test_path = data / "test" / "test.jsonl"
    test = _read(test_path)
    write_jsonl(test_path, [*test, train[0]])
    result = _check(setup)
    assert result.exit_code == 1
    entry = json.loads((data / "MANIFEST_leakage.json").read_text())["test_sets"]["test"]
    assert entry["shared_records"] == [train[0]["id"]]
    assert entry["shared_labels"] == [train[0]["id"]]
    assert entry["over_threshold"] == 1
    assert entry["max_similarity"] == 1.0


def test_check_leakage_catches_a_near_duplicate_text_in_an_extra_test_set(setup: Path) -> None:
    _gen(setup)
    data = setup.parent / "data"
    train = [r for r in _read(data / "train" / "train.jsonl") if r["source"] == "template"]
    # A new label and id, but the text of a training item with one word changed.
    other = _read(data / "val" / "val.jsonl")[0]
    near = {
        "id": "hm-999",
        "text": train[0]["text"].replace("Számla", "Szamla", 1),
        "invoice": {**other["invoice"], "invoice_number": "X-1"},
    }
    extra = setup.parent / "missing.jsonl"
    write_jsonl(extra, [near])
    result = _check(setup)
    assert result.exit_code == 1
    assert "FAIL  missing" in result.output
    entry = json.loads((data / "MANIFEST_leakage.json").read_text())["test_sets"]["missing"]
    assert entry["shared_records"] == entry["shared_labels"] == []
    assert entry["closest"][0]["train_val"] == train[0]["id"]


def test_write_splits_train_val_only(setup: Path) -> None:
    cfg = yaml.safe_load(setup.read_text(encoding="utf-8"))
    cfg["write_splits"] = ["train", "val"]
    setup.write_text(yaml.safe_dump(cfg, allow_unicode=True), encoding="utf-8")
    result = _gen(setup)
    assert result.exit_code == 0, result.output
    data = setup.parent / "data"
    assert not (data / "test").exists()
    manifest = json.loads((data / "MANIFEST_splits.json").read_text(encoding="utf-8"))
    assert set(manifest["splits"]) == {"train", "val"}
    assert len(_read(data / "train" / "train.jsonl")) == 42  # same split as with all three


def test_leakage_uses_test_path(setup: Path) -> None:
    _gen(setup)
    data = setup.parent / "data"
    train = _read(data / "train" / "train.jsonl")
    # The synthetic test file lives elsewhere; out_dir has none.
    elsewhere = setup.parent / "elsewhere" / "synthetic_test.jsonl"
    write_jsonl(elsewhere, [train[0]])
    (data / "test" / "test.jsonl").unlink()
    cfg = yaml.safe_load(setup.read_text(encoding="utf-8"))
    cfg["test_path"] = str(elsewhere)
    setup.write_text(yaml.safe_dump(cfg, allow_unicode=True), encoding="utf-8")
    result = _check(setup)
    assert result.exit_code == 1  # the copied training item is found in the file test_path names
    entry = json.loads((data / "MANIFEST_leakage.json").read_text())["test_sets"]["test"]
    assert entry["path"].endswith("synthetic_test.jsonl")
    assert entry["shared_records"] == [train[0]["id"]]


def test_gen_data_with_ocr_share_and_fallback(setup: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """All samples go to OCR; a fake Tesseract fails for some, which fall back and are counted."""
    ocr_yaml = setup.parent / "ocr.yaml"
    ocr_yaml.write_text(
        yaml.safe_dump(
            {
                "seed": 3,
                "sample_rate": 1.0,
                "fonts": [{"name": "Arial", "path": "C:/Windows/Fonts/arial.ttf", "size_pt": 10}],
                "cache_dir": str(setup.parent / "ocr_cache"),
                "tesseract_path": "tesseract",
                "workers": 1,
            }
        ),
        encoding="utf-8",
    )
    if not Path("C:/Windows/Fonts/arial.ttf").exists():
        pytest.skip("needs Arial")
    cfg = yaml.safe_load(setup.read_text(encoding="utf-8"))
    cfg.update(
        ocr_config=str(ocr_yaml),
        write_splits=["train", "val"],
        extra_templates=["letterhead_compact"],
    )
    setup.write_text(yaml.safe_dump(cfg, allow_unicode=True), encoding="utf-8")
    calls = 0

    def fake_ocr(image: Any, **kw: Any) -> str:
        nonlocal calls
        calls += 1
        return "x" if calls % 2 else "szöveg " * 3000

    monkeypatch.setattr(cli, "ocr", fake_ocr)
    result = _gen(setup)
    assert result.exit_code == 0, result.output
    data = setup.parent / "data"
    manifest = json.loads((data / "MANIFEST_splits.json").read_text(encoding="utf-8"))
    for split in ("train", "val"):
        info = manifest["splits"][split]
        assert sum(info["by_treatment"].values()) == info["n"]
        assert info["by_treatment"].get("ocr", 0) + info["ocr_dropped"] == info["n"]  # rate 1.0
        rows = _read(data / split / f"{split}.jsonl")
        assert sum(bool(r.get("ocr_dropped")) for r in rows) == info["ocr_dropped"]
    assert manifest["splits"]["train"]["ocr_dropped"] + manifest["splits"]["val"]["ocr_dropped"] > 0
