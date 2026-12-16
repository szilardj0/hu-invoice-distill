"""Template renderer: every template shows every label value, deterministically."""

import random
import re
from datetime import date
from functools import cache
from pathlib import Path

import pytest

from hu_invoice.config import GenerationConfig, load_config
from hu_invoice.generator.records import GeneratedRecord, generate_records
from hu_invoice.generator.render import (
    EXTRA_TEMPLATES,
    LABELS,
    TEMPLATE_DIR,
    TEMPLATES,
    TEMPLATES_BY_ID,
    _original_number,
    render,
)
from hu_invoice.value_presence import missing_values

CONFIG = Path(__file__).parents[1] / "configs" / "generation.yaml"
TEMPLATE_IDS = [t.template_id for t in TEMPLATES]
EXTRA_IDS = [t.template_id for t in EXTRA_TEMPLATES]


@cache
def _records() -> list[GeneratedRecord]:
    return list(generate_records(load_config(CONFIG, GenerationConfig), 250))


def test_fifteen_to_twenty_five_templates_in_several_families() -> None:
    assert 15 <= len(TEMPLATES) <= 25
    assert len(set(TEMPLATE_IDS)) == len(TEMPLATE_IDS)
    families = {t.family for t in TEMPLATES}
    assert len(families) >= 4
    assert all(sum(t.family == f for t in TEMPLATES) >= 2 for f in families)


def test_every_template_file_is_registered() -> None:
    files = {p.stem for p in TEMPLATE_DIR.glob("*.j2") if not p.stem.startswith("_")}
    assert files == set(TEMPLATE_IDS) | set(EXTRA_IDS)


@pytest.mark.parametrize("template_id", TEMPLATE_IDS)
def test_every_value_is_present_in_every_render(template_id: str) -> None:
    for i, rec in enumerate(_records()):
        rendered = render(rec, template_id, variant=i % 3)
        missing = missing_values(rec.invoice, rendered.text)
        assert not missing, f"{rec.record_id}: {missing}\n{rendered.text}"


def test_renders_cover_all_scenarios_and_invoice_types() -> None:
    assert {r.scenario for r in _records()} >= {"domestic", "aam_seller", "eu_goods"}
    assert {r.invoice.invoice_type for r in _records()} == {
        "normal",
        "storno",
        "modifying",
        "advance",
    }


def test_render_is_deterministic_and_variant_changes_style() -> None:
    rec = _records()[0]
    assert render(rec, "classic_a") == render(rec, "classic_a")
    texts = {render(rec, "classic_a", variant=v).text for v in range(5)}
    assert len(texts) > 1


def test_original_invoice_number_differs_from_own() -> None:
    for rec in _records():
        if rec.invoice.invoice_type in ("storno", "modifying"):
            text = render(rec, "classic_a").text
            line = next(s for s in text.splitlines() if s.startswith("Az eredeti számla"))
            assert line.split(": ", 1)[1] != rec.invoice.invoice_number


def test_no_unrendered_template_syntax_or_python_reprs() -> None:
    for rec in _records()[:50]:
        for tid in TEMPLATE_IDS:
            text = render(rec, tid).text
            for bad in ("{{", "{%", "None", "Decimal(", "datetime."):
                assert bad not in text, (tid, bad)


def test_vat_rate_and_vat_amount_columns_have_different_labels() -> None:
    for rec in _records()[:100]:
        for v in range(3):
            header = render(rec, "classic_a", variant=v).text.split("\n-")[0].splitlines()[-1]
            cells = re.split(r"s{2,}", header.strip())
            assert cells.count("ÁFA") <= 1, header


@pytest.mark.parametrize(
    ("number", "expected"),
    [
        ("VSZ202400150", r"VSZ2024\d{5}"),  # year and sequence in one digit run
        ("VSZ202400001", r"VSZ2023\d{5}"),  # first of the year -> previous year
        ("SZ-2024/00042", r"SZ-2024/000[0-4]\d"),
        ("SZ-2024/00001", r"SZ-2023/\d{5}"),
        ("INV-2024-0001", r"INV-2023-\d{4}"),
        ("E-KSZ-2024-1", r"E-KSZ-2023-\d"),
        ("2024-000777", r"2024-000\d{3}"),
    ],
)
def test_original_number_is_earlier_in_the_same_series(number: str, expected: str) -> None:
    rec = _records()[0]
    inv = rec.invoice.model_copy(update={"invoice_number": number, "issue_date": date(2024, 5, 1)})
    for seed in range(20):
        original = _original_number(inv, random.Random(seed))
        assert re.fullmatch(expected, original), original
        assert original != number
        assert len(original) == len(number)


# ---------------------------------------------------------------- letterhead (v2 extras)


def test_extra_templates_are_a_separate_letterhead_family() -> None:
    assert len(EXTRA_IDS) == 3
    assert {t.family for t in EXTRA_TEMPLATES} == {"letterhead"}
    assert not set(EXTRA_IDS) & set(TEMPLATE_IDS)
    assert set(TEMPLATES_BY_ID) == set(TEMPLATE_IDS) | set(EXTRA_IDS)


@pytest.mark.parametrize("template_id", EXTRA_IDS)
def test_letterhead_renders_every_value(template_id: str) -> None:
    for i, rec in enumerate(generate_records(load_config(CONFIG, GenerationConfig), 200)):
        text = render(rec, template_id, variant=i % 3).text
        assert missing_values(rec.invoice, text) == [], f"{rec.record_id}\n{text}"


@pytest.mark.parametrize("template_id", EXTRA_IDS)
def test_letterhead_has_no_party_labels(template_id: str) -> None:
    # Only a label (word followed by a colon) is forbidden; the legally required notes may
    # mention "vevő" in running text.
    words = "|".join(re.escape(w) for w in LABELS["seller"] + LABELS["buyer"])
    label = re.compile(rf"(?<!\w)(?:{words})\s*:", re.IGNORECASE)
    for rec in _records():
        text = render(rec, template_id).text
        assert not label.search(text), text


@pytest.mark.parametrize("template_id", EXTRA_IDS)
def test_letterhead_buyer_left(template_id: str) -> None:
    for rec in _records():
        lines = render(rec, template_id).text.splitlines()
        seller = next(i for i, ln in enumerate(lines) if rec.invoice.seller.name in ln)
        buyer = next(i for i, ln in enumerate(lines) if rec.invoice.buyer.name in ln)
        assert buyer > seller, "\n".join(lines)
        assert lines[buyer].startswith(rec.invoice.buyer.name), "\n".join(lines)
