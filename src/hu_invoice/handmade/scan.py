"""Simulated scans of exported PDFs, read back with real OCR (Tesseract).

A clean PDF page is rasterized, then degraded the way a cheap office scan is (slight skew,
blur, sensor noise, JPEG compression) and passed to Tesseract with the Hungarian model. The OCR
output becomes the model input; the label stays the record (as with noise.py). Whether every
value was on the page is checked on the clean PDF text, before scanning. The degradation and
OCR core lives in hu_invoice.scan; it is re-exported here.
"""

import random
from pathlib import Path

import pypdfium2 as pdfium  # type: ignore[import-untyped]
from PIL import Image

from hu_invoice.scan import ScanParams, clean_ocr_text, degrade, has_language, ocr, scan_params

__all__ = [
    "ScanParams",
    "degrade",
    "has_language",
    "ocr",
    "rasterize",
    "scan_and_ocr",
    "scan_params",
]


def rasterize(pdf: Path, dpi: int) -> list[Image.Image]:
    doc = pdfium.PdfDocument(pdf)
    try:
        return [page.render(scale=dpi / 72).to_pil().convert("L") for page in doc]
    finally:
        doc.close()


def scan_and_ocr(
    pdf: Path, rng: random.Random, tesseract: Path, tessdata_dir: Path | None = None
) -> tuple[str, ScanParams]:
    params = scan_params(rng)
    pages = [degrade(p, params, rng.randrange(2**32)) for p in rasterize(pdf, params.dpi)]
    text = "\n".join(ocr(p, tesseract, tessdata_dir=tessdata_dir) for p in pages)
    return clean_ocr_text(text), params
