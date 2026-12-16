"""Feasibility gate for real OCR noise (v2 plan, task 2).

OCRs the clean text of template-rendered training rows with real Tesseract and measures how
often "27%"-style percentages and decimal-comma amounts ("843,42") do not survive. The OCR
noise is only worth building if real Tesseract damages these tokens at a useful rate.

    uv run python scripts/ocr_feasibility.py --config configs/ocr_noise.yaml
"""

from __future__ import annotations

import json
import random
import re
from pathlib import Path
from typing import Annotated, Any

import typer

from hu_invoice.config import OcrNoiseConfig, load_config
from hu_invoice.generator.ocr_noise import ocr_params, ocr_text
from hu_invoice.scan import ocr

PERCENT = re.compile(r"\d{1,2} ?%")
COMMA = re.compile(r"\d,\d{2}\b")

app = typer.Typer(add_completion=False)


def _kept(tokens: list[str], ocr_out: str) -> tuple[list[str], list[str]]:
    kept = [t for t in tokens if t in ocr_out]
    return kept, [t for t in tokens if t not in ocr_out]


@app.command()
def main(
    config: Annotated[Path, typer.Option("--config")] = Path("configs/ocr_noise.yaml"),
    seed: Annotated[int | None, typer.Option("--seed")] = None,
    n: Annotated[int, typer.Option("--n")] = 100,
    data: Annotated[Path, typer.Option("--data")] = Path("data/train/train.jsonl"),
    out: Annotated[Path, typer.Option("--out")] = Path("results/ocr_feasibility/report.json"),
) -> None:
    cfg = load_config(config, OcrNoiseConfig)
    seed = cfg.seed if seed is None else seed
    with data.open(encoding="utf-8") as fh:
        rows = [r for r in map(json.loads, fh) if r["source"] == "template"]
    rows = random.Random(seed).sample(rows, n)

    def run(image: Any) -> str:
        return ocr(image, cfg.tesseract_path, tessdata_dir=cfg.tessdata_dir)

    stats = {"percent": [0, 0], "comma": [0, 0]}  # [tokens, kept]
    lost: dict[str, list[dict[str, str]]] = {"percent": [], "comma": []}
    for row in rows:
        out_text = ocr_text(row["text"], ocr_params(row["record_id"], cfg), cfg, run)
        for kind, pattern in (("percent", PERCENT), ("comma", COMMA)):
            tokens = pattern.findall(row["text"])
            kept, missing = _kept(tokens, out_text)
            stats[kind][0] += len(tokens)
            stats[kind][1] += len(kept)
            for token in missing:
                lost[kind].append({"record_id": row["record_id"], "token": token})
    report: dict[str, Any] = {"seed": seed, "n": n, "data": str(data)}
    for kind in ("percent", "comma"):
        total, kept_n = stats[kind]
        report[f"{kind}_tokens" if kind == "percent" else "comma_amounts"] = total
        report[f"{kind}_kept"] = kept_n
        report[f"{kind}_loss"] = (total - kept_n) / total if total else None
        report[f"{kind}_loss_examples"] = lost[kind][:3]
    out.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    out.write_bytes(text.encode("utf-8"))
    typer.echo(text)


if __name__ == "__main__":
    app()
