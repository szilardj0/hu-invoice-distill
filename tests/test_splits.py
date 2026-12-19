"""Split assignment, template hold-out and sample building."""

import subprocess
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

from hu_invoice.config import (
    DataConfig,
    FontConfig,
    GenerationConfig,
    NoiseConfig,
    OcrNoiseConfig,
    load_config,
)
from hu_invoice.generator.records import GeneratedRecord, generate_records
from hu_invoice.generator.render import EXTRA_TEMPLATES, TEMPLATES
from hu_invoice.generator.splits import (
    apply_ocr,
    assign_splits,
    build_sample,
    choose_template,
    template_pools,
)
from hu_invoice.schema import Invoice
from hu_invoice.value_presence import missing_values

ROOT = Path(__file__).parents[1]
CFG = load_config(ROOT / "configs" / "data.yaml", DataConfig)
NOISE = load_config(ROOT / "configs" / "noise.yaml", NoiseConfig)
V1_TEST_ONLY = ["classic_footer_bank", "two_col_buyer_first", "export_fixed", "letter_numbered"]
V1_SEEN_IDS = [
    "classic_a", "classic_b", "classic_boxed", "classic_vat_summary",
    "two_col_header", "two_col_meta_right", "receipt_narrow", "receipt_compact",
    "export_kv", "export_csv", "export_pipe", "letter_freelancer", "letter_email",
]  # fmt: skip
EXTRA_IDS = [t.template_id for t in EXTRA_TEMPLATES]
IDS = [f"rec-{i:06d}" for i in range(100)]


@pytest.fixture(scope="module")
def records() -> list[GeneratedRecord]:
    gen = load_config(ROOT / "configs" / "generation.yaml", GenerationConfig)
    return list(generate_records(gen, 40))


def test_split_sizes_and_disjointness() -> None:
    split = assign_splits(IDS, val_size=10, test_size=15, seed=1)
    assert set(split) == set(IDS)
    counts = {s: sum(v == s for v in split.values()) for s in ("train", "val", "test")}
    assert counts == {"train": 75, "val": 10, "test": 15}


def test_split_ignores_input_order_and_depends_on_seed() -> None:
    a = assign_splits(IDS, 10, 15, seed=1)
    assert assign_splits(list(reversed(IDS)), 10, 15, seed=1) == a
    assert assign_splits(IDS, 10, 15, seed=2) != a


def test_split_rejects_no_training_records_and_duplicates() -> None:
    with pytest.raises(ValueError, match="no training"):
        assign_splits(IDS, 50, 50, seed=1)
    with pytest.raises(ValueError, match="duplicate"):
        assign_splits([*IDS, IDS[0]], 10, 10, seed=1)


def test_template_pools_partition_the_templates() -> None:
    pools = template_pools(CFG.test_only_templates)
    ids = {t.template_id for t in pools.seen} | {t.template_id for t in pools.unseen}
    assert ids == {t.template_id for t in TEMPLATES}
    assert {t.template_id for t in pools.unseen} == set(CFG.test_only_templates)
    assert not {t.template_id for t in pools.seen} & set(CFG.test_only_templates)


def test_template_pools_reject_bad_configs() -> None:
    with pytest.raises(ValueError, match="unknown"):
        template_pools(["no_such_template"])
    with pytest.raises(ValueError, match="every template"):
        template_pools([t.template_id for t in TEMPLATES])


def test_train_and_val_never_get_a_test_only_template() -> None:
    pools = template_pools(CFG.test_only_templates)
    for rid in IDS:
        for split in ("train", "val"):
            spec, unseen = choose_template(rid, split, pools, 1.0, seed=1)
            assert not unseen
            assert spec in pools.seen


def test_unseen_share_controls_test_templates() -> None:
    pools = template_pools(CFG.test_only_templates)
    always = [choose_template(rid, "test", pools, 1.0, 1) for rid in IDS]
    never = [choose_template(rid, "test", pools, 0.0, 1) for rid in IDS]
    assert all(unseen and spec in pools.unseen for spec, unseen in always)
    assert not any(unseen for _, unseen in never)
    half = sum(choose_template(rid, "test", pools, 0.5, 1)[1] for rid in IDS)
    assert 30 <= half <= 70


def test_template_sample_has_gold_label_and_every_value(records: list[GeneratedRecord]) -> None:
    pools = template_pools(CFG.test_only_templates)
    for record in records:
        row = build_sample(record, "train", None, pools, CFG, NOISE)
        assert row["id"] == f"train-{record.record_id}"
        assert row["source"] == "template"
        assert not row["unseen_layout"]
        assert Invoice.model_validate(row["invoice"]) == record.invoice
        assert missing_values(record.invoice, row.get("clean_text", row["text"])) == []
        # clean_text exactly when noise changed the text
        assert ("clean_text" in row) == bool(row["noise_ops"])
        if row["noise_ops"]:
            assert row["clean_text"] != row["text"]


def test_some_samples_get_noise(records: list[GeneratedRecord]) -> None:
    pools = template_pools(CFG.test_only_templates)
    noisy = sum(bool(build_sample(r, "val", None, pools, CFG, NOISE)["noise_ops"]) for r in records)
    assert 0 < noisy < len(records)


def test_teacher_render_replaces_the_template(records: list[GeneratedRecord]) -> None:
    pools = template_pools(CFG.test_only_templates)
    teacher_row = {
        "id": records[0].record_id,
        "style": "email",
        "number_style": "space_comma",
        "date_style": "long",
        "text": "Tisztelt Partnerünk!\nSzámla ...\n",
    }
    row = build_sample(records[0], "test", teacher_row, pools, CFG, NOISE)
    assert row["source"] == "teacher"
    assert row["template_id"] == "teacher_email"
    assert row["family"] == "teacher"
    assert row["unseen_layout"] is False
    assert row.get("clean_text", row["text"]) == teacher_row["text"]


def test_v1_pools_unchanged() -> None:
    assert [t.template_id for t in template_pools(V1_TEST_ONLY).seen] == V1_SEEN_IDS
    assert [t.template_id for t in template_pools(V1_TEST_ONLY).unseen] == V1_TEST_ONLY


def test_extra_pool() -> None:
    pools = template_pools(V1_TEST_ONLY, EXTRA_IDS)
    assert [t.template_id for t in pools.seen] == [*V1_SEEN_IDS, *EXTRA_IDS]
    assert [t.template_id for t in pools.unseen] == V1_TEST_ONLY
    with pytest.raises(ValueError, match="unknown extra"):
        template_pools(V1_TEST_ONLY, ["nope"])
    with pytest.raises(ValueError, match="unknown extra"):
        template_pools(V1_TEST_ONLY, ["classic_a"])  # a v1 template is not an extra


# ---------------------------------------------------------------- v2: real OCR share

ARIAL = Path("C:/Windows/Fonts/arial.ttf")


def ocr_cfg(tmp_path: Path, sample_rate: float = 1.0, **kw: Any) -> OcrNoiseConfig:
    return OcrNoiseConfig(
        seed=1,
        sample_rate=sample_rate,
        fonts=[FontConfig(name="Arial", path=ARIAL, size_pt=10)],
        cache_dir=tmp_path / "cache",
        tesseract_path=Path("tesseract"),
        **kw,
    )


needs_arial = pytest.mark.skipif(not ARIAL.exists(), reason="needs Arial")


def test_v1_rows_have_no_v2_keys(records: list[GeneratedRecord]) -> None:
    pools = template_pools(CFG.test_only_templates)
    for r in records:
        row = build_sample(r, "train", None, pools, CFG, NOISE)
        assert not {"treatment", "ocr", "ocr_dropped"} & set(row)


@needs_arial
def test_ocr_row_skips_synthetic_noise(records: list[GeneratedRecord], tmp_path: Path) -> None:
    pools = template_pools(CFG.test_only_templates)
    cfg = ocr_cfg(tmp_path)
    rows = [build_sample(r, "train", None, pools, CFG, NOISE, cfg) for r in records]
    for row in rows:
        assert row["treatment"] == "ocr"
        assert row["noise_ops"] == ["ocr"]
        assert row["text"] == row["clean_text"]
        assert set(row["ocr"]) == {
            "font", "size_pt", "dpi", "angle", "blur", "noise", "jpeg_quality"
        }  # fmt: skip
        assert row["ocr"]["font"] == "Arial"
    none = ocr_cfg(tmp_path, sample_rate=0.0)
    other = [build_sample(r, "train", None, pools, CFG, NOISE, none) for r in records]
    assert {r["treatment"] for r in other} == {"clean", "synthetic_noise"}
    assert all("ocr" not in r for r in other)
    for r in other:
        assert (r["treatment"] == "synthetic_noise") == bool(r["noise_ops"])


@needs_arial
def test_apply_ocr_fills_text(records: list[GeneratedRecord], tmp_path: Path) -> None:
    pools = template_pools(CFG.test_only_templates)
    cfg = ocr_cfg(tmp_path)
    rows = [build_sample(r, "train", None, pools, CFG, NOISE, cfg) for r in records[:6]]
    clean = [r["clean_text"] for r in rows]

    def fake(image: Image.Image) -> str:
        return "ABC " * 400

    counts = apply_ocr(rows, cfg, fake, NOISE)
    assert counts == {"ocr": 6, "ocr_dropped": 0}
    for r in rows:  # every page's read-back, joined (long texts span pages)
        assert set(r["text"].split()) == {"ABC"}
        assert r["treatment"] == "ocr"
        assert r["text"] != r["clean_text"]
    assert [r["clean_text"] for r in rows] == clean


@needs_arial
def test_ocr_failure_falls_back(records: list[GeneratedRecord], tmp_path: Path) -> None:
    pools = template_pools(CFG.test_only_templates)
    cfg = ocr_cfg(tmp_path, workers=1)
    rows = [build_sample(r, "train", None, pools, CFG, NOISE, cfg) for r in records[:2]]
    calls = 0

    def flaky(image: Image.Image) -> str:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise subprocess.CalledProcessError(1, "tesseract")
        return "x"  # far below min_char_ratio of the clean text

    counts = apply_ocr(rows, cfg, flaky, NOISE)
    assert counts == {"ocr": 0, "ocr_dropped": 2}
    for row in rows:
        assert row["ocr_dropped"] is True
        assert row["treatment"] in ("clean", "synthetic_noise")
        assert "ocr" not in row
        assert row["text"].strip() and row["text"] != "x"
        assert (row["treatment"] == "synthetic_noise") == bool(row["noise_ops"])
        assert ("clean_text" in row) == bool(row["noise_ops"])
