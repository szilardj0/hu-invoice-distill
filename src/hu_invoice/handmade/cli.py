"""Test set CLI: `python -m hu_invoice.handmade.cli cards|fill|sample|extract|review|build`."""

import csv
import json
import random
import webbrowser
from dataclasses import asdict
from pathlib import Path
from typing import Annotated, Any

import typer

from hu_invoice.config import GenerationConfig, HandmadeConfig, load_config
from hu_invoice.generator.io import write_jsonl
from hu_invoice.handmade.cards import cards_document, make_cards
from hu_invoice.handmade.fill import tools
from hu_invoice.handmade.pipeline import build_rows, fill_items, sample_spot_checks
from hu_invoice.handmade.scan import has_language, scan_and_ocr
from hu_invoice.handmade.server import serve
from hu_invoice.handmade.store import (
    Paths,
    extract_all,
    new_item,
    save_item,
)

app = typer.Typer(no_args_is_help=True, add_completion=False)

ConfigOpt = Annotated[Path, typer.Option(help="Hand-made test set config YAML.")]
RootOpt = Annotated[Path, typer.Option(help="Working directory of the test set.")]
DEFAULT_CONFIG = Path("configs/handmade.yaml")
DEFAULT_ROOT = Path("data/handmade")


@app.callback()
def main() -> None:
    """Build the hand-made test set: data cards -> real tools -> exports -> reviewed labels."""


def _config(config: Path, seed: int | None) -> HandmadeConfig:
    cfg = load_config(config, HandmadeConfig)
    return cfg if seed is None else cfg.model_copy(update={"seed": seed})


@app.command()
def cards(
    config: ConfigOpt = DEFAULT_CONFIG,
    seed: Annotated[int | None, typer.Option(help="Override the config's seed.")] = None,
    root: RootOpt = DEFAULT_ROOT,
) -> None:
    """Write printable data cards and one item file per card (existing items are kept)."""
    cfg = _config(config, seed)
    gen = load_config(cfg.generation_config, GenerationConfig)
    paths = Paths(root, cfg.test_set_name)
    made = make_cards(cfg, gen)
    root.mkdir(parents=True, exist_ok=True)
    paths.exports.mkdir(exist_ok=True)
    paths.cards.write_text(cards_document(made), encoding="utf-8", newline="\n")
    created = 0
    for card in made:
        if paths.item(card.card_id).exists():
            continue
        item = new_item(card.card_id, "card", card.layout)
        item |= {
            "category": card.category,
            "record_id": card.record.record_id,
            "notes": list(card.notes),
            "invoice": card.record.invoice.model_dump(mode="json"),
        }
        save_item(paths, item)
        created += 1
    if not paths.layouts.exists():
        layouts = sorted({c.layout for c in made})
        with paths.layouts.open("w", encoding="utf-8", newline="") as fh:
            writer = csv.writer(fh, lineterminator="\n")
            writer.writerow(["layout", "tool", "description"])
            writer.writerows([layout, "", ""] for layout in layouts)
    typer.echo(f"{len(made)} cards in {paths.cards}; {created} new item files in {paths.items}")


@app.command()
def extract(root: RootOpt = DEFAULT_ROOT) -> None:
    """Extract text from every file in exports/ (named like hm-001.pdf or own-001.txt)."""
    report = extract_all(Paths(root))
    typer.echo(f"Extracted {len(report['extracted'])} exports.")
    if report["new_own"]:
        typer.echo(f"New own invoices to label: {', '.join(report['new_own'])}")
    for key, what in (("bad_name", "unexpected file name"), ("unknown", "no such card")):
        for name in report[key]:
            typer.echo(f"Skipped {name}: {what} (use hm-001.pdf or own-001.pdf)", err=True)


@app.command()
def review(
    root: RootOpt = DEFAULT_ROOT,
    port: Annotated[int, typer.Option(help="Local port.")] = 8765,
    browser: Annotated[bool, typer.Option(help="Open the page in the browser.")] = True,
) -> None:
    """Open the local review page (Ctrl+C stops it)."""
    server = serve(Paths(root), port)
    url = f"http://127.0.0.1:{port}/"
    typer.echo(f"Review page: {url}  (Ctrl+C to stop)")
    if browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        typer.echo("Stopped.")
    finally:
        server.server_close()


def _tools(paths: Paths) -> dict[str, str]:
    if not paths.layouts.exists():
        return {}
    with paths.layouts.open(encoding="utf-8", newline="") as fh:
        return {row["layout"]: row["tool"] for row in csv.DictReader(fh)}


@app.command()
def fill(
    config: ConfigOpt = DEFAULT_CONFIG,
    seed: Annotated[int | None, typer.Option(help="Override the config's seed.")] = None,
    root: RootOpt = DEFAULT_ROOT,
    only: Annotated[list[str] | None, typer.Option(help="Only these ids (repeatable).")] = None,
    force: Annotated[bool, typer.Option(help="Re-export even if a PDF exists.")] = False,
) -> None:
    """Fill cards into their layout's template, export to PDF, extract text, scan + OCR a share."""
    cfg = _config(config, seed)
    paths = Paths(root, cfg.test_set_name)
    ocr = None
    if has_language(cfg.tesseract_path, "hun", cfg.tessdata_dir):
        tesseract, tessdata = cfg.tesseract_path, cfg.tessdata_dir

        def ocr(pdf: Path, rng: random.Random) -> tuple[str, dict[str, Any]]:
            text, params = scan_and_ocr(pdf, rng, tesseract, tessdata)
            return text, asdict(params)
    else:
        typer.echo(
            f"Tesseract with Hungarian (hun) not found at {cfg.tesseract_path}: "
            "scanned items wait for OCR."
        )
    with tools(cfg.edge_path) as export:
        report = fill_items(paths, cfg, export, ocr, set(only) if only else None, force)
    typer.echo(f"Done: {dict(sorted(report.items()))}")


@app.command()
def sample(
    config: ConfigOpt = DEFAULT_CONFIG,
    seed: Annotated[int | None, typer.Option(help="Override the config's seed.")] = None,
    root: RootOpt = DEFAULT_ROOT,
) -> None:
    """Pick the random spot-check sample (tops up to spot_check_size; picks stay picked)."""
    cfg = _config(config, seed)
    chosen = sample_spot_checks(Paths(root, cfg.test_set_name), cfg.spot_check_size, cfg.seed)
    typer.echo(f"Spot-check sample: {len(chosen)} items: {', '.join(chosen)}")


@app.command()
def build(
    config: ConfigOpt = DEFAULT_CONFIG,
    seed: Annotated[int | None, typer.Option(help="Unused: building is deterministic.")] = None,
    root: RootOpt = DEFAULT_ROOT,
) -> None:
    """Write <test_set_name>.jsonl (the config's set name) from every finished item."""
    del seed  # every CLI takes --seed (CLAUDE.md)
    cfg = _config(config, None)
    paths = Paths(root, cfg.test_set_name)
    rows, manifest = build_rows(paths, _tools(paths))
    write_jsonl(paths.test_set, rows)
    (root / "MANIFEST.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    typer.echo(f"Wrote {len(rows)} invoices to {paths.test_set}")
    typer.echo(json.dumps(manifest, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    app()
