from pathlib import Path

import pytest
from PIL import Image
from pydantic import ValidationError

from hu_invoice.config import FontConfig, OcrNoiseConfig
from hu_invoice.generator.ocr_noise import (
    ocr_params,
    ocr_text,
    rasterize_text,
    selected_for_ocr,
)

ARIAL = Path("C:/Windows/Fonts/arial.ttf")
pytestmark = pytest.mark.skipif(not ARIAL.exists(), reason="needs Arial")


def make_cfg(tmp_path: Path) -> OcrNoiseConfig:
    return OcrNoiseConfig(
        seed=1,
        sample_rate=0.25,
        fonts=[FontConfig(name="Arial", path=ARIAL, size_pt=10)],
        cache_dir=tmp_path / "cache",
        tesseract_path=Path("tesseract"),
    )


def test_selection_rate(tmp_path: Path) -> None:
    cfg = make_cfg(tmp_path)
    ids = [f"rec-{i:06d}" for i in range(10_000)]
    share = sum(selected_for_ocr(i, cfg) for i in ids) / len(ids)
    assert abs(share - 0.25) <= 0.02
    assert selected_for_ocr(ids[7], cfg) == selected_for_ocr(ids[7], cfg)


def test_params_deterministic(tmp_path: Path) -> None:
    cfg = make_cfg(tmp_path)
    assert ocr_params("rec-1", cfg) == ocr_params("rec-1", cfg)
    assert any(ocr_params(f"rec-{i}", cfg) != ocr_params("rec-1", cfg) for i in range(2, 20))


def test_rasterize_single_page(tmp_path: Path) -> None:
    font = make_cfg(tmp_path).fonts[0]
    pages = rasterize_text("\n".join(f"Sor {i}: 1 234,50 Ft" for i in range(10)), font, 200)
    assert len(pages) == 1
    assert pages[0].mode == "L"
    assert abs(pages[0].size[0] - round(210 / 25.4 * 200)) <= 1
    assert abs(pages[0].size[1] - round(297 / 25.4 * 200)) <= 1
    assert min(pages[0].tobytes()) < 128


def test_long_line_wraps_inside_the_text_area(tmp_path: Path) -> None:
    font = make_cfg(tmp_path).fonts[0]
    pages = rasterize_text(" ".join(["szó"] * 200) + "\n" + "x" * 500, font, 100)
    assert len(pages) == 1
    width = pages[0].size[0]
    margin = round(15 / 25.4 * 100)
    # Nothing is drawn in the margins (the page is white there).
    assert pages[0].crop((0, 0, margin - 2, pages[0].size[1])).getextrema()[0] == 255
    assert pages[0].crop((width - margin + 2, 0, width, pages[0].size[1])).getextrema()[0] == 255


def test_long_text_spans_pages(tmp_path: Path) -> None:
    cfg = make_cfg(tmp_path)
    text = "\n".join(f"sor {i}" for i in range(400))
    params = ocr_params("rec-1", cfg)
    assert len(rasterize_text(text, params.font, params.scan.dpi)) >= 2
    calls: list[Image.Image] = []

    def fake(image: Image.Image) -> str:
        calls.append(image)
        return f"page{len(calls) - 1}"

    result = ocr_text(text, params, cfg, fake)
    assert result.startswith("page0\npage1")
    assert result.splitlines() == [f"page{i}" for i in range(len(calls))]


def test_ocr_cache_hit_skips_tesseract(tmp_path: Path) -> None:
    cfg = make_cfg(tmp_path)
    params = ocr_params("rec-1", cfg)
    count = 0

    def fake(image: Image.Image) -> str:
        nonlocal count
        count += 1
        return "text"

    first = ocr_text("egy sor", params, cfg, fake)
    assert count == 1
    assert ocr_text("egy sor", params, cfg, fake) == first
    assert count == 1


def test_missing_font_rejected(tmp_path: Path) -> None:
    with pytest.raises(ValidationError):
        OcrNoiseConfig(
            seed=1,
            sample_rate=0.25,
            fonts=[FontConfig(name="Nope", path=tmp_path / "nope.ttf", size_pt=10)],
            tesseract_path=Path("tesseract"),
        )


def test_cache_key_includes_tessdata(tmp_path: Path) -> None:
    cfg = make_cfg(tmp_path)
    params = ocr_params("rec-1", cfg)
    count = 0

    def fake(image: Image.Image) -> str:
        nonlocal count
        count += 1
        return "text"

    ocr_text("egy sor", params, cfg, fake)
    ocr_text("egy sor", params, cfg, fake)
    assert count == 1
    other = cfg.model_copy(update={"tessdata_dir": tmp_path / "newer_tessdata"})
    ocr_text("egy sor", params, other, fake)
    assert count == 2  # other language data: no stale reuse


def test_cache_write_uses_a_unique_temp_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = make_cfg(tmp_path)
    params = ocr_params("rec-1", cfg)
    written: list[Path] = []
    real = Path.write_bytes

    def spy(self: Path, data: bytes) -> int:
        written.append(self)
        return real(self, data)

    monkeypatch.setattr(Path, "write_bytes", spy)
    for _ in range(2):
        ocr_text("egy sor", params, cfg, lambda image: "text")
        for f in cfg.cache_dir.glob("*.txt"):
            f.unlink()  # force a second write of the same key
    assert len(written) == 2
    assert written[0] != written[1]
    assert all(p.name.endswith(".tmp") for p in written)
    assert not list(cfg.cache_dir.glob("*.tmp"))
