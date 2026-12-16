"""Train/val/test samples from records and renders (SPEC §5.3).

Records are split first, so no invoice is in two splits. Each record then becomes exactly one
sample: its teacher render when one passed the checks, else a template render. Templates in
`test_only_templates` render test samples only, so the synthetic test set can be scored on
seen and unseen layouts separately. Noise is decided per record, in every split.
"""

import random
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from hu_invoice.config import DataConfig, NoiseConfig
from hu_invoice.generator.noise import maybe_add_noise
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
) -> dict[str, Any]:
    """One JSONL row: input text, gold invoice and the facts the eval breaks results down by."""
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
    noised = maybe_add_noise(clean, record.record_id, noise_cfg)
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
    row["invoice"] = record.invoice.model_dump(mode="json")
    return row
