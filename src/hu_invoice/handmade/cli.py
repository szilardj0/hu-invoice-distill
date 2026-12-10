"""Hand-made test set CLI: `python -m hu_invoice.handmade.cli cards|extract|review|build`."""

import csv
import json
import webbrowser
from collections import Counter
from pathlib import Path
from typing import Annotated, Any

import typer

from hu_invoice.config import GenerationConfig, HandmadeConfig, load_config
from hu_invoice.generator.io import write_jsonl
from hu_invoice.handmade.cards import cards_document, make_cards
from hu_invoice.handmade.server import serve
from hu_invoice.handmade.store import (
    Paths,
    check_item,
    extract_all,
    item_ids,
    load_item,
    new_item,
    read_text,
    save_item,
    valid_checks,
)
from hu_invoice.schema import Invoice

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
    paths = Paths(root)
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
def build(root: RootOpt = DEFAULT_ROOT) -> None:
    """Write test_handmade.jsonl from every item checked twice; report the rest."""
    paths = Paths(root)
    tools = _tools(paths)
    rows: list[dict[str, Any]] = []
    states: Counter[str] = Counter()
    for item_id in item_ids(paths):
        item = load_item(paths, item_id)
        text = read_text(paths, item_id)
        if valid_checks(item, text) < 2:
            states[check_item(item, text).status] += 1
            continue
        states["done"] += 1
        rows.append(
            {
                "id": item_id,
                "source": item["source"],
                "layout": item["layout"],
                "tool": tools.get(item["layout"] or "", ""),
                "category": item["category"],
                "text": text,
                "invoice": Invoice.model_validate(item["invoice"]).model_dump(mode="json"),
            }
        )
    write_jsonl(paths.test_set, rows)
    manifest = {"items": len(rows), "by_state": dict(sorted(states.items()))}
    (root / "MANIFEST.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    typer.echo(f"Wrote {len(rows)} reviewed invoices to {paths.test_set}; states: {dict(states)}")


if __name__ == "__main__":
    app()
