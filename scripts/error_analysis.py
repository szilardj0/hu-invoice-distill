"""Error analysis (SPEC section 8): categorize the failed invoices of a scored run.

Each invoice that is not fully correct gets every category whose rule it meets, so the counts
add up to more than the number of failures. The rules are explicit and deterministic, so the
table in the README is generated, not hand-made; a sample of each category was read to check
that the rule names what actually went wrong (docs/decisions.md).

    uv run python scripts/error_analysis.py --run qwen3.5-2b_s20261215 --set test_handmade
"""

from __future__ import annotations

import json
import random
from collections import Counter
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Annotated, Any

import typer

from hu_invoice.evaluate import parse_output, score_one

AMOUNT_FIELDS = ("quantity", "unit_price_net", "net_amount", "vat_amount", "gross_amount")
PARTY_IDS = (
    "seller.name",
    "buyer.name",
    "seller.tax_number",
    "buyer.tax_number",
    "seller.bank_account",
    "invoice_number",
)
DATA = {
    "test": "data/test/test.jsonl",
    "test_handmade": "data/handmade/test_handmade.jsonl",
    "test_external2": "data/external2/test_external2.jsonl",
}

app = typer.Typer(add_completion=False)


def _decimal(value: Any) -> Decimal | None:
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None


def _swapped(gold: dict[str, Any], pred: dict[str, Any]) -> bool:
    seller, buyer = pred.get("seller") or {}, pred.get("buyer") or {}
    pairs = (
        (seller.get("name"), gold["buyer"]["name"]),
        (buyer.get("name"), gold["seller"]["name"]),
        (seller.get("tax_number"), gold["buyer"]["tax_number"]),
    )
    return any(p is not None and p == g for p, g in pairs)


def categorize(row: dict[str, Any], raw: str | None) -> set[str]:
    """The categories of one failed invoice (empty if it is fully correct)."""
    gold = row["invoice"] if isinstance(row["invoice"], dict) else json.loads(row["invoice"])
    score = score_one(gold, raw)
    if score.fully_correct:
        return set()
    pred = parse_output(raw).data or {}
    found: set[str] = set()
    if not score.json_valid:
        found.add("schema-invalid output")
    swapped = _swapped(gold, pred)
    if swapped:
        found.add("seller and buyer swapped")
    gold_items, pred_items = gold["line_items"], pred.get("line_items") or []
    pairs = list(zip(gold_items, pred_items, strict=False))
    if any(str(g["vat_rate"]).isdigit() and not str(p.get("vat_rate")).isdigit() for g, p in pairs):
        found.add("VAT percentage read as an exemption code")
    pred_gross, gold_gross = _decimal(pred.get("total_gross")), _decimal(gold["total_gross"])
    dropped = False
    if pred_gross is not None and gold_gross:  # an amount written without its decimal point
        dropped = pred_gross == gold_gross * 100
    if dropped:
        found.add("decimal point dropped")
    if len(gold_items) != len(pred_items):
        found.add("line items merged, split or missed")
    if any(g.get("description") != p.get("description") for g, p in pairs):
        found.add("item description")
    if not dropped and any(str(g.get(f)) != str(p.get(f)) for g, p in pairs for f in AMOUNT_FIELDS):
        found.add("item quantity or amounts")
    if not swapped:
        if not (score.fields["seller.address"] and score.fields["buyer.address"]):
            found.add("address")
        if not all(score.fields[f] for f in PARTY_IDS):
            found.add("name or identifier")
    if not score.fields["invoice_type"]:
        found.add("invoice type")
    if score.json_valid and not all(
        score.fields[f] for f in ("issue_date", "delivery_date", "due_date")
    ):
        found.add("date")
    return found or {"other"}


def group_of(row: dict[str, Any]) -> str | None:
    """The scanned/pdf group of an invoice (the breakdown used in the metrics files)."""
    return None if "scanned" not in row else ("scanned" if row["scanned"] else "pdf")


def vat_rate_line_mismatches(row: dict[str, Any], raw: str | None) -> tuple[int, int]:
    """(gold lines whose vat_rate was not matched, gold lines), as the vat_rate metric counts."""
    gold = row["invoice"] if isinstance(row["invoice"], dict) else json.loads(row["invoice"])
    score = score_one(gold, raw)
    return score.gold_items - score.item_field_hits["vat_rate"], score.gold_items


def by_group(
    rows: dict[str, dict[str, Any]],
    preds: dict[str, str | None],
    failed: dict[str, set[str]],
) -> dict[str, Any]:
    """Invoice, failure, category and VAT-rate line counts per scanned/pdf group."""
    groups: dict[str, dict[str, Any]] = {}
    for i, row in rows.items():
        g = group_of(row)
        if g is None:
            continue
        cell = groups.setdefault(
            g,
            {"invoices": 0, "failed": 0, "categories": Counter(), "vat_rate_line_mismatches": 0},
        )
        cell["invoices"] += 1
        miss, total = vat_rate_line_mismatches(row, preds[i])
        cell["vat_rate_line_mismatches"] += miss
        cell["gold_lines"] = cell.get("gold_lines", 0) + total
        if i in failed:
            cell["failed"] += 1
            cell["categories"].update(failed[i])
    return {
        g: {**c, "categories": dict(c["categories"].most_common())}
        for g, c in sorted(groups.items())
    }


@app.command()
def main(
    run: Annotated[str, typer.Option(help="Run id under results/.")],
    set_name: Annotated[
        str, typer.Option("--set", help="test, test_handmade or test_external2.")
    ] = "test_handmade",
    sample: Annotated[int, typer.Option(help="Count a random sample of this many failures.")] = 0,
    seed: Annotated[int, typer.Option(help="Seed of the sample.")] = 0,
    config: Annotated[Path, typer.Option(help="Data config, for the record.")] = Path(
        "configs/data.yaml"
    ),
    results: Annotated[Path, typer.Option(help="Results root.")] = Path("results"),
) -> None:
    rows = {
        r["id"]: r
        for r in map(json.loads, Path(DATA[set_name]).read_text(encoding="utf-8").splitlines())
    }
    preds_path = results / run / f"predictions_{set_name}.jsonl"
    preds = {
        p["id"]: p["output"]
        for p in map(json.loads, preds_path.read_text(encoding="utf-8").splitlines())
    }
    failed = {i: c for i in sorted(rows) if (c := categorize(rows[i], preds[i]))}
    ids = sorted(failed)
    if sample and sample < len(ids):
        ids = sorted(random.Random(seed).sample(ids, sample))
    counts = Counter(c for i in ids for c in failed[i])
    report = {
        "run": run,
        "set": set_name,
        "config": str(config),
        "invoices": len(rows),
        "failed": len(failed),
        "counted": len(ids),
        "sample_seed": seed if sample else None,
        "categories": dict(counts.most_common()),
        "vat_rate_line_mismatches": sum(
            vat_rate_line_mismatches(rows[i], preds[i])[0] for i in rows
        ),
        "gold_lines": sum(vat_rate_line_mismatches(rows[i], preds[i])[1] for i in rows),
        "by_scanned": by_group(rows, preds, failed),
        "examples": {c: [i for i in ids if c in failed[i]][:5] for c in counts},
    }
    out = results / "error_analysis" / f"{run}__{set_name}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    typer.echo(f"{run} on {set_name}: {len(failed)} failed, {len(ids)} counted -> {out}")
    for name, n in counts.most_common():
        typer.echo(f"  {n:4d}  {name}")


if __name__ == "__main__":
    app()
