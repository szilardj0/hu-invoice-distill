import random
from pathlib import Path
from typing import Any

import pytest

from hu_invoice.config import NoiseConfig, load_config
from hu_invoice.generator.noise import add_noise, maybe_add_noise

TEXT = """SZÁMLA
Eladó: Példa Szoftver Kft., 1052 Budapest, Váci utca 12. 3/4.
Megnevezés          Menny.   Egységár      Nettó
Szoftverfejlesztés       2     15 000     30 000
Fizetendő összesen: 38 100 Ft, fizetési határidő 2026.03.10.
"""


def _cfg(**overrides: Any) -> NoiseConfig:
    data: dict[str, Any] = {
        "seed": 1,
        "sample_rate": 1.0,
        "char_swap_rate": 0.0,
        "accent_drop_rate": 0.0,
        "line_break_rate": 0.0,
        "merge_columns_rate": 0.0,
        "stray_text_rate": 0.0,
    }
    data.update(overrides)
    return NoiseConfig.model_validate(data)


def test_shipped_config_loads() -> None:
    cfg = load_config(Path("configs/noise.yaml"), NoiseConfig)
    assert cfg.sample_rate == 0.25


def test_merge_columns_collapses_gaps_only_inside_lines() -> None:
    out = add_noise(TEXT, random.Random(0), _cfg(merge_columns_rate=1.0))
    assert out.ops == ("merge_columns",)
    assert "Szoftverfejlesztés 2 15 000 30 000" in out.text
    assert "  " not in out.text


def test_line_break_splits_long_lines_at_a_space() -> None:
    out = add_noise(TEXT, random.Random(0), _cfg(line_break_rate=1.0))
    assert out.ops == ("line_break",)
    assert out.text.count("\n") > TEXT.count("\n")
    assert out.text.replace("\n", " ").split() == TEXT.replace("\n", " ").split()


def test_accent_drop_strips_a_stretch_of_lines() -> None:
    out = add_noise(TEXT, random.Random(3), _cfg(accent_drop_rate=1.0))
    assert out.ops == ("accent_drop",)
    changed = [
        (a, b) for a, b in zip(TEXT.splitlines(), out.text.splitlines(), strict=True) if a != b
    ]
    assert changed
    assert all(b.isascii() for _, b in changed)


def test_char_swap_uses_ocr_confusions() -> None:
    out = add_noise("10 500 Ft\n", random.Random(0), _cfg(char_swap_rate=1.0))
    assert out == add_noise("10 500 Ft\n", random.Random(0), _cfg(char_swap_rate=1.0))
    assert out.text == "lO SOO Ft\n"
    assert out.ops == ("char_swap",)


def test_stray_text_adds_a_line_without_values() -> None:
    out = add_noise(TEXT, random.Random(0), _cfg(stray_text_rate=1.0))
    assert out.ops == ("stray_text",)
    extra = set(out.text.splitlines()) - set(TEXT.splitlines())
    assert len(extra) == 1
    assert not any(c.isdigit() for c in extra.pop().replace("1/1", "").replace("1 / 1", ""))


@pytest.mark.parametrize("seed", range(20))
def test_at_least_one_op_always_applies(seed: int) -> None:
    out = add_noise(TEXT, random.Random(seed), _cfg())
    assert out.ops
    assert out.text != TEXT


def test_text_without_confusables_gets_stray_text() -> None:
    out = add_noise("Ár: xyz\n", random.Random(0), _cfg())
    assert out.ops == ("stray_text",)


def test_maybe_add_noise_is_deterministic_and_respects_the_rate() -> None:
    cfg = _cfg(sample_rate=0.25, char_swap_rate=0.05)
    results = [maybe_add_noise(TEXT, f"s{i}", cfg) for i in range(400)]
    assert results == [maybe_add_noise(TEXT, f"s{i}", cfg) for i in range(400)]
    noisy = sum(bool(r.ops) for r in results)
    assert 70 <= noisy <= 130
    assert all(r.text == TEXT for r in results if not r.ops)
