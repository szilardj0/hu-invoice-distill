"""Real OCR noise for training text: rasterize, degrade like a cheap scan, read back with Tesseract.

The expensive step (Tesseract) is cached on disk, keyed by text and parameters, so an
interrupted run resumes where it stopped.
"""

import hashlib
import random
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from hu_invoice.config import FontConfig, OcrNoiseConfig
from hu_invoice.scan import ScanParams, clean_ocr_text, degrade, scan_params

A4_MM = (210, 297)
MARGIN_MM = 15
LINE_HEIGHT = 1.25


@dataclass(frozen=True)
class OcrParams:
    font: FontConfig
    scan: ScanParams
    noise_seed: int


def selected_for_ocr(record_id: str, cfg: OcrNoiseConfig) -> bool:
    return random.Random(f"ocr:{cfg.seed}:{record_id}").random() < cfg.sample_rate


def ocr_params(record_id: str, cfg: OcrNoiseConfig) -> OcrParams:
    rng = random.Random(f"ocr-params:{cfg.seed}:{record_id}")
    font = rng.choice(cfg.fonts)
    return OcrParams(font=font, scan=scan_params(rng), noise_seed=rng.randrange(2**31))


def _wrap(line: str, font: ImageFont.FreeTypeFont, width: float) -> list[str]:
    """Break a line at the last space that fits; hard-wrap a word wider than the line."""
    out: list[str] = []
    rest = line
    while font.getlength(rest) > width:
        fit = 1
        while fit < len(rest) and font.getlength(rest[: fit + 1]) <= width:
            fit += 1
        space = rest.rfind(" ", 1, fit + 1)
        if space > 0:
            out.append(rest[:space].rstrip())
            rest = rest[space:].lstrip(" ")
        else:
            out.append(rest[:fit])
            rest = rest[fit:]
    out.append(rest)
    return out


def rasterize_text(text: str, font_cfg: FontConfig, dpi: int) -> list[Image.Image]:
    """White A4 pages ("L") at `dpi`; text flows over as many pages as it needs."""
    px = dpi / 25.4
    size = (round(A4_MM[0] * px), round(A4_MM[1] * px))
    margin = round(MARGIN_MM * px)
    font = ImageFont.truetype(str(font_cfg.path), round(font_cfg.size_pt * dpi / 72))
    step = font.size * LINE_HEIGHT
    lines: list[str] = []
    for raw in text.split("\n"):
        lines.extend(_wrap(raw.rstrip(), font, size[0] - 2 * margin))
    per_page = max(1, int((size[1] - 2 * margin) // step))
    pages: list[Image.Image] = []
    for start in range(0, max(len(lines), 1), per_page):
        page = Image.new("L", size, 255)
        draw = ImageDraw.Draw(page)
        for n, line in enumerate(lines[start : start + per_page]):
            draw.text((margin, margin + n * step), line, font=font, fill=0)
        pages.append(page)
    return pages


def ocr_text(
    text: str,
    params: OcrParams,
    cfg: OcrNoiseConfig,
    run_ocr: Callable[[Image.Image], str],
) -> str:
    # The OCR engine and its language data are part of the key: new data must not reuse old text.
    ident = f"{params!r}|{cfg.tesseract_path}|{cfg.tessdata_dir}"
    key = hashlib.sha256(f"{text}\0{ident}".encode()).hexdigest()
    cached = cfg.cache_dir / f"{key}.txt"
    if cached.exists():
        return cached.read_text(encoding="utf-8")
    pages = rasterize_text(text, params.font, params.scan.dpi)
    texts = [
        run_ocr(degrade(page, params.scan, params.noise_seed + i)) for i, page in enumerate(pages)
    ]
    result = clean_ocr_text("\n".join(texts))
    cfg.cache_dir.mkdir(parents=True, exist_ok=True)
    tmp = Path(f"{cached}.{uuid.uuid4().hex}.tmp")  # unique: workers may race on one key
    tmp.write_bytes(result.encode("utf-8"))
    tmp.replace(cached)
    return result
