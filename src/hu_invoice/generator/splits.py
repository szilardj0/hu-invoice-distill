"""Train/val/test samples from records and renders (SPEC §5.3).

Records are split first, so no invoice is in two splits. Each record then becomes exactly one
sample: its teacher render when one passed the checks, else a template render. Templates in
`test_only_templates` render test samples only, so the synthetic test set can be scored on
seen and unseen layouts separately. Noise is decided per record, in every split.
"""

import random
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Any

from PIL import Image

from hu_invoice.config import DataConfig, NoiseConfig, OcrNoiseConfig
from hu_invoice.generator.noise import maybe_add_noise
from hu_invoice.generator.ocr_noise import ocr_params, ocr_text, selected_for_ocr
from hu_invoice.generator.records import GeneratedRecord
from hu_invoice.generator.render import (
    EXTRA_TEMPLATES,
    TEMPLATES,
    TemplateSpec,
    render,
)

SPLITS = ("train", "val", "test")
TEACHER_FAMILY = "teacher"


def assign_splits(
    record_ids: Sequence[str], val_size: int, test_size: int, seed: int
) -> dict[str, str]:
    """record id -> split: a seeded shuffle, the first test_size go to test, the next val_size
    to val, the rest to train. Depends only on the ids and the seed, not on their order."""
    if val_size + test_size >= len(record_ids):
        raise ValueError(
            f"val_size + test_size ({val_size + test_size}) leaves no training records "
            f"out of {len(record_ids)}"
        )
    if len(set(record_ids)) != len(record_ids):
        raise ValueError("duplicate record ids")
    ids = sorted(record_ids)
    random.Random(f"split:{seed}").shuffle(ids)
    split = {rid: "train" for rid in ids}
    for rid in ids[:test_size]:
        split[rid] = "test"
    for rid in ids[test_size : test_size + val_size]:
        split[rid] = "val"
    return split


@dataclass(frozen=True)
class TemplatePools:
    seen: tuple[TemplateSpec, ...]
    unseen: tuple[TemplateSpec, ...]


def template_pools(test_only: Sequence[str], extra: Sequence[str] = ()) -> TemplatePools:
    """Seen and unseen layouts. `extra` ids (from EXTRA_TEMPLATES) are appended to the seen
    pool, after the v1 templates, so the v1 pools keep their content and order."""
    unknown = sorted(set(test_only) - {t.template_id for t in TEMPLATES})
    if unknown:
        raise ValueError(f"unknown test-only templates: {unknown}")
    extras = {t.template_id: t for t in EXTRA_TEMPLATES}
    bad = sorted(set(extra) - set(extras))
    if bad:
        raise ValueError(f"unknown extra templates: {bad}")
    seen = tuple(t for t in TEMPLATES if t.template_id not in test_only)
    seen += tuple(extras[i] for i in dict.fromkeys(extra))
    if not seen:
        raise ValueError("every template is test-only: training would see no layout")
    return TemplatePools(seen, tuple(t for t in TEMPLATES if t.template_id in test_only))


def choose_template(
    record_id: str, split: str, pools: TemplatePools, unseen_share: float, seed: int
) -> tuple[TemplateSpec, bool]:
    """The template for one record and whether its layout is unseen in training."""
    rng = random.Random(f"template:{seed}:{record_id}")
    if split == "test" and rng.random() < unseen_share:
        return rng.choice(pools.unseen), True
    return rng.choice(pools.seen), False


def build_sample(
    record: GeneratedRecord,
    split: str,
    teacher_row: Mapping[str, Any] | None,
    pools: TemplatePools,
    cfg: DataConfig,
    noise_cfg: NoiseConfig,
    ocr_cfg: OcrNoiseConfig | None = None,
) -> dict[str, Any]:
    """One JSONL row: input text, gold invoice and the facts the eval breaks results down by.

    With `ocr_cfg`, a share of the records is marked for real OCR instead of synthetic noise:
    the row keeps the clean text until `apply_ocr` replaces it, and every row gets a
    `treatment`. Without it, rows are exactly the v1 rows.
    """
    if teacher_row is not None:
        clean = str(teacher_row["text"])
        meta = {
            "source": "teacher",
            "template_id": f"{TEACHER_FAMILY}_{teacher_row['style']}",
            "family": TEACHER_FAMILY,
            "unseen_layout": False,
            "number_style": teacher_row["number_style"],
            "date_style": teacher_row["date_style"],
        }
    else:
        spec, unseen = choose_template(
            record.record_id, split, pools, cfg.test_unseen_share, cfg.seed
        )
        rendered = render(record, spec.template_id)
        clean = rendered.text
        meta = {
            "source": "template",
            "template_id": spec.template_id,
            "family": spec.family,
            "unseen_layout": unseen,
            "number_style": rendered.number_style,
            "date_style": rendered.date_style,
        }
    use_ocr = ocr_cfg is not None and selected_for_ocr(record.record_id, ocr_cfg)
    noised = maybe_add_noise(clean, record.record_id, noise_cfg)
    if use_ocr:  # OCR samples get no synthetic noise
        noised = type(noised)(text=clean, ops=("ocr",))
    row: dict[str, Any] = {
        "id": f"{split}-{record.record_id}",
        "record_id": record.record_id,
        "split": split,
        **meta,
        "scenario": record.scenario,
        "noise_ops": list(noised.ops),
        "text": noised.text,
    }
    if noised.ops:  # lets the "without noise" ablation train on the same records, clean
        row["clean_text"] = clean
    if ocr_cfg is not None:
        row["treatment"] = "ocr" if use_ocr else "synthetic_noise" if noised.ops else "clean"
        if use_ocr:
            params = ocr_params(record.record_id, ocr_cfg)
            row["ocr"] = {
                "font": params.font.name,
                "size_pt": params.font.size_pt,
                "dpi": params.scan.dpi,
                "angle": params.scan.angle,
                "blur": params.scan.blur,
                "noise": params.scan.noise,
                "jpeg_quality": params.scan.jpeg_quality,
            }
    row["invoice"] = record.invoice.model_dump(mode="json")
    return row


def apply_ocr(
    rows: list[dict[str, Any]],
    cfg: OcrNoiseConfig,
    run_ocr: Callable[[Image.Image], str],
    noise_cfg: NoiseConfig,
) -> Counter[str]:
    """Replace the text of every `treatment == "ocr"` row with its OCR read-back, in place.

    A sample whose OCR raises (Tesseract missing, failing or timing out) or returns less than
    `cfg.min_char_ratio` of the clean text's characters reverts to its non-OCR version (the
    seeded synthetic noise, or clean) and is flagged `ocr_dropped`; the run goes on. Returns
    how many rows ended as OCR and how many were dropped.
    """
    targets = [r for r in rows if r.get("treatment") == "ocr"]

    def read(row: dict[str, Any]) -> str | None:
        try:
            text = ocr_text(row["clean_text"], ocr_params(row["record_id"], cfg), cfg, run_ocr)
        except Exception:  # CalledProcessError, TimeoutExpired, OSError, ...: all mean "no OCR"
            return None
        return text if len(text) >= cfg.min_char_ratio * len(row["clean_text"]) else None

    with ThreadPoolExecutor(max_workers=cfg.workers) as pool:
        results = list(pool.map(read, targets))  # in row order: no dependence on timing

    counts: Counter[str] = Counter({"ocr": 0, "ocr_dropped": 0})
    for row, text in zip(targets, results, strict=True):
        if text is not None:
            row["text"] = text
            counts["ocr"] += 1
            continue
        clean = row["clean_text"]
        noised = maybe_add_noise(clean, row["record_id"], noise_cfg)
        row["text"] = noised.text
        row["noise_ops"] = list(noised.ops)
        row["treatment"] = "synthetic_noise" if noised.ops else "clean"
        row["ocr_dropped"] = True
        del row["ocr"]
        if not noised.ops:
            del row["clean_text"]
        counts["ocr_dropped"] += 1
    return counts
