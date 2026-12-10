"""Simulated scans of exported PDFs, read back with real OCR (Tesseract).

A clean PDF page is rasterized, then degraded the way a cheap office scan is (slight skew,
blur, sensor noise, JPEG compression) and passed to Tesseract with the Hungarian model. The OCR
output becomes the model input; the label stays the record (as with noise.py). Whether every
value was on the page is checked on the clean PDF text, before scanning.
"""

import io
import random
import subprocess
from dataclasses import dataclass
from pathlib import Path

import pypdfium2 as pdfium  # type: ignore[import-untyped]
from PIL import Image, ImageFilter


@dataclass(frozen=True)
class ScanParams:
    dpi: int
    angle: float  # degrees
    blur: float  # Gaussian radius in pixels
    noise: float  # 0..1 share of the noise image blended in
    jpeg_quality: int


def scan_params(rng: random.Random) -> ScanParams:
    return ScanParams(
        dpi=rng.choice((200, 250, 300)),
        angle=rng.uniform(-1.5, 1.5),
        blur=rng.uniform(0.3, 1.0),
        noise=rng.uniform(0.04, 0.12),
        jpeg_quality=rng.randint(35, 75),
    )


def rasterize(pdf: Path, dpi: int) -> list[Image.Image]:
    doc = pdfium.PdfDocument(pdf)
    try:
        return [page.render(scale=dpi / 72).to_pil().convert("L") for page in doc]
    finally:
        doc.close()


def degrade(page: Image.Image, params: ScanParams, seed: int) -> Image.Image:
    img = page.rotate(params.angle, resample=Image.Resampling.BICUBIC, expand=True, fillcolor=255)
    img = img.filter(ImageFilter.GaussianBlur(params.blur))
    # Seeded noise (Image.effect_noise cannot be seeded), kept light: values 128..255.
    raw = random.Random(seed).randbytes(img.size[0] * img.size[1])
    noise = Image.frombytes("L", img.size, raw).point(lambda v: 128 + v // 2)
    img = Image.blend(img, noise, params.noise)
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=params.jpeg_quality)
    return Image.open(io.BytesIO(buf.getvalue()))


def _data_args(tessdata_dir: Path | None) -> list[str]:
    return ["--tessdata-dir", str(tessdata_dir)] if tessdata_dir is not None else []


def has_language(tesseract: Path, lang: str = "hun", tessdata_dir: Path | None = None) -> bool:
    """Whether Tesseract has the language data (the installer makes it optional)."""
    if not tesseract.exists():
        return False
    done = subprocess.run(
        [str(tesseract), *_data_args(tessdata_dir), "--list-langs"],
        capture_output=True,
        check=False,
        timeout=60,
    )
    listed = (done.stdout + done.stderr).decode("utf-8", "replace").split()
    return lang in listed


def ocr(
    image: Image.Image, tesseract: Path, lang: str = "hun", tessdata_dir: Path | None = None
) -> str:
    buf = io.BytesIO()
    image.save(buf, "PNG")
    done = subprocess.run(
        [str(tesseract), *_data_args(tessdata_dir), "stdin", "stdout", "-l", lang, "--psm", "4"],
        input=buf.getvalue(),
        capture_output=True,
        check=True,
        timeout=300,
    )
    return done.stdout.decode("utf-8")


def scan_and_ocr(
    pdf: Path, rng: random.Random, tesseract: Path, tessdata_dir: Path | None = None
) -> tuple[str, ScanParams]:
    params = scan_params(rng)
    pages = [degrade(p, params, rng.randrange(2**32)) for p in rasterize(pdf, params.dpi)]
    text = "\n".join(ocr(p, tesseract, tessdata_dir=tessdata_dir) for p in pages)
    lines = [line.rstrip() for line in text.replace("\f", "\n").split("\n")]
    return "\n".join(lines).strip("\n") + "\n", params
