"""Data generation CLI: `python -m hu_invoice.generator.cli gen-records ...`."""

import hashlib
import json
from collections import Counter
from collections.abc import Callable
from pathlib import Path
from typing import Annotated

import typer

from hu_invoice.config import GenerationConfig, load_config
from hu_invoice.generator.records import GeneratedRecord, generate_record, generate_records
from hu_invoice.generator.render import TEMPLATES, render
from hu_invoice.validators import validate_invoice
from hu_invoice.value_presence import missing_values

app = typer.Typer(no_args_is_help=True, add_completion=False)


@app.callback()
def main() -> None:
    """Generate synthetic Hungarian invoice data."""


def _generator_hash() -> str:
    """Hash of the generator's code and vocabulary: data changes even when the config doesn't."""
    h = hashlib.sha256()
    for name in ("records.py", "vocab.py"):
        h.update((Path(__file__).parent / name).read_bytes().replace(b"\r\n", b"\n"))
    return h.hexdigest()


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
        "generator_sha256": _generator_hash(),
        "output_sha256": hashlib.sha256(out.read_bytes()).hexdigest(),
        "validator_failures": failures,
        "scenarios": dict(sorted(scenarios.items())),
    }
    with (out.parent / "MANIFEST.json").open("w", encoding="utf-8", newline="\n") as fh:
        fh.write(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
    typer.echo(f"Wrote {n} records to {out} ({failures} validator failures)")
    if failures:
        raise typer.Exit(code=1)


# What the review samples must show, in order; each picks the first unused matching record.
_SAMPLE_WANTS: list[Callable[[GeneratedRecord], bool]] = [
    lambda r: r.scenario == "domestic" and r.invoice.invoice_type == "normal",
    lambda r: r.scenario == "domestic" and len(r.invoice.line_items) >= 6,
    lambda r: r.private_buyer,
    lambda r: r.scenario == "aam_seller",
    lambda r: r.scenario == "tam_service",
    lambda r: any(li.vat_rate == "FAD" for li in r.invoice.line_items),
    lambda r: any(li.vat_rate == "0" for li in r.invoice.line_items),
    lambda r: r.scenario == "eu_goods",
    lambda r: r.scenario == "eu_services",
    lambda r: r.scenario == "export_goods",
    lambda r: r.scenario == "third_country",
    lambda r: r.invoice.invoice_type == "storno",
    lambda r: r.invoice.invoice_type == "modifying",
    lambda r: r.invoice.invoice_type == "advance",
    lambda r: r.dropped_optional,
    lambda r: r.scenario == "domestic" and r.invoice.currency == "EUR",
    lambda r: r.invoice.seller.name.endswith("e.v."),
    lambda r: (
        r.invoice.seller.bank_account is not None and r.invoice.seller.bank_account[:2] == "HU"
    ),
    lambda r: r.scenario == "domestic",
    lambda r: r.scenario == "domestic",
]


@app.command("render-samples")
def render_samples(
    config: Annotated[Path, typer.Option(help="Generation config YAML.")] = Path(
        "configs/generation.yaml"
    ),
    seed: Annotated[int | None, typer.Option(help="Override the config's seed.")] = None,
    out: Annotated[Path, typer.Option(help="Output directory.")] = Path("data/samples"),
) -> None:
    """Render 20 varied records (one per template, then extras) for a realism review."""
    cfg = load_config(config, GenerationConfig)
    if seed is not None:
        cfg = cfg.model_copy(update={"seed": seed})
    out.mkdir(parents=True, exist_ok=True)
    used: set[int] = set()
    rows = []
    for k, want in enumerate(_SAMPLE_WANTS):
        index = next(i for i in range(100_000) if i not in used and want(generate_record(cfg, i)))
        used.add(index)
        record = generate_record(cfg, index)
        spec = TEMPLATES[k % len(TEMPLATES)]
        rendered = render(record, spec.template_id)
        missing = missing_values(record.invoice, rendered.text)
        if missing:
            raise typer.BadParameter(f"{record.record_id} / {spec.template_id}: {missing}")
        name = f"sample_{k + 1:02d}_{spec.template_id}.txt"
        with (out / name).open("w", encoding="utf-8", newline="\n") as fh:
            fh.write(rendered.text)
        rows.append(
            {
                **record.to_json_dict(),
                "template_id": spec.template_id,
                "family": spec.family,
                "text": rendered.text,
            }
        )
    with (out / "samples.jsonl").open("w", encoding="utf-8", newline="\n") as fh:
        for row in rows:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    typer.echo(f"Wrote {len(rows)} samples to {out}")


if __name__ == "__main__":
    app()
