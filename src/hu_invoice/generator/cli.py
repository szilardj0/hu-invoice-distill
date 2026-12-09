"""Data generation CLI: `python -m hu_invoice.generator.cli gen-records ...`."""

import hashlib
import json
from collections import Counter
from pathlib import Path
from typing import Annotated

import typer

from hu_invoice.config import GenerationConfig, load_config
from hu_invoice.generator.records import generate_records
from hu_invoice.validators import validate_invoice

app = typer.Typer(no_args_is_help=True, add_completion=False)


@app.callback()
def main() -> None:
    """Generate synthetic Hungarian invoice data."""


@app.command("gen-records")
def gen_records(
    config: Annotated[Path, typer.Option(help="Generation config YAML.")] = Path(
        "configs/generation.yaml"
    ),
    seed: Annotated[int | None, typer.Option(help="Override the config's seed.")] = None,
    n: Annotated[int, typer.Option("-n", help="Number of records.")] = 10_000,
    out: Annotated[Path, typer.Option(help="Output JSONL path.")] = Path(
        "data/raw_records/records.jsonl"
    ),
) -> None:
    """Write N ground-truth records as JSONL, plus MANIFEST.json next to them."""
    cfg = load_config(config, GenerationConfig)
    if seed is not None:
        cfg = cfg.model_copy(update={"seed": seed})

    out.parent.mkdir(parents=True, exist_ok=True)
    scenarios: Counter[str] = Counter()
    failures = 0
    with out.open("w", encoding="utf-8", newline="\n") as fh:
        for record in generate_records(cfg, n):
            if validate_invoice(record.invoice):
                failures += 1
            scenarios[record.scenario] += 1
            fh.write(json.dumps(record.to_json_dict(), ensure_ascii=False) + "\n")

    manifest = {
        "n": n,
        "seed": cfg.seed,
        "config": config.as_posix(),
        "config_sha256": hashlib.sha256(cfg.model_dump_json().encode("utf-8")).hexdigest(),
        "output_sha256": hashlib.sha256(out.read_bytes()).hexdigest(),
        "validator_failures": failures,
        "scenarios": dict(sorted(scenarios.items())),
    }
    with (out.parent / "MANIFEST.json").open("w", encoding="utf-8", newline="\n") as fh:
        fh.write(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
    typer.echo(f"Wrote {n} records to {out} ({failures} validator failures)")
    if failures:
        raise typer.Exit(code=1)


if __name__ == "__main__":
    app()
