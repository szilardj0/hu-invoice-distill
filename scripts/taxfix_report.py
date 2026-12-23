"""Tax-number repair report: repairs per class, tax swaps before/after, pre-registered verdicts.

Reads results/<run>/ and results/<run>_taxfix/ predictions and the comparison files of
`make compare BASE=<run> CAND=<run>_taxfix SET=<set>`; writes <out-dir>/summary.json and
summary.md. Verdict rules are fixed in docs/superpowers/specs/2026-12-23-taxfix-design.md.
"""

from __future__ import annotations

import copy
import json
import statistics
import sys
from collections import Counter
from pathlib import Path
from typing import Annotated, Any

import typer

from hu_invoice.evaluate import parse_output, same
from hu_invoice.postal_county import load_postal_counties
from hu_invoice.postprocess import repair_tax_numbers

RUNS = [
    "teacher_gptoss120b_v2",
    "qwen3.5-2b_v2_s20261215",
    "qwen3.5-2b_v2_s20261216",
    "qwen3.5-2b_v2_s20261217",
    "qwen3.5-2b_s20261215_datefmt",
    "qwen3.5-2b_s20261216_datefmt",
    "qwen3.5-2b_s20261217_datefmt",
]
TEACHER = "teacher_gptoss120b_v2"
V2_PREFIX = "qwen3.5-2b_v2_"
PRIMARY_SET = "test_external2"
CONTROL_SETS = ("test", "test_handmade")
CLASSES = ("correct_repair", "wrong_repair", "neutral_repair")
CAVEAT = (
    "Our records follow the NAV county rule by construction; on real invoices it holds for most "
    "companies but not all (e.g. after a seat move), so these gains are an upper bound."
)
POST_HOC = (
    "External set 2 is where the defect was found: its result is post-hoc, not a pre-registered "
    "test. Set 1 and the synthetic test are controls."
)

app = typer.Typer(add_completion=False)


def _tax(data: dict[str, Any] | None, party: str) -> Any:
    block = (data or {}).get(party)
    return block.get("tax_number") if isinstance(block, dict) else None


def _both_right(gold: dict[str, Any], pred: dict[str, Any] | None) -> bool:
    return all(same("id", _tax(gold, p), _tax(pred, p)) for p in ("seller", "buyer"))


def classify(
    gold: dict[str, Any], before: dict[str, Any] | None, after: dict[str, Any] | None
) -> str:
    """What the repair did to one invoice's tax numbers."""
    pair = [(_tax(d, "seller"), _tax(d, "buyer")) for d in (before, after)]
    if pair[0] == pair[1]:
        return "unchanged"
    if _both_right(gold, after):
        return "correct_repair"
    if _both_right(gold, before):
        return "wrong_repair"
    return "neutral_repair"


def tax_swapped(gold: dict[str, Any], pred: dict[str, Any] | None) -> bool:
    """A party carries the other party's tax number."""
    seller, buyer = _tax(pred, "seller"), _tax(pred, "buyer")
    return (seller is not None and same("id", _tax(gold, "buyer"), seller)) or (
        buyer is not None and same("id", _tax(gold, "seller"), buyer)
    )


def gold_check(rows: list[dict[str, Any]], table: dict[str, int]) -> dict[str, int]:
    """Exercise the rule on gold invoices (val only): it must never fire on them, and after the
    two tax numbers (and EU VAT numbers) are crossed it should swap them back."""
    out = dict.fromkeys(
        (
            "fired_on_gold",
            "crossable",
            "repaired_after_crossing",
            "repaired_wrongly_after_crossing",
        ),
        0,
    )
    for row in rows:
        inv = row["invoice"] if isinstance(row["invoice"], dict) else json.loads(row["invoice"])
        out["fired_on_gold"] += repair_tax_numbers(inv, table)[1]
        if _tax(inv, "seller") is None or _tax(inv, "buyer") is None:
            continue
        out["crossable"] += 1
        crossed = copy.deepcopy(inv)
        for key in ("tax_number", "eu_vat_number"):
            crossed["seller"][key], crossed["buyer"][key] = (
                inv["buyer"].get(key),
                inv["seller"].get(key),
            )
        fixed, changed = repair_tax_numbers(crossed, table)
        if changed:
            right = _both_right(inv, fixed)
            out["repaired_after_crossing" if right else "repaired_wrongly_after_crossing"] += 1
    return {"n": len(rows), **out}


def _address(data: dict[str, Any] | None, party: str) -> Any:
    block = (data or {}).get(party)
    return block.get("address") if isinstance(block, dict) else None


def addresses_crossed(gold: dict[str, Any], pred: dict[str, Any] | None) -> bool:
    """A party carries the other party's address (exact match after the scorer's text rules,
    so OCR-damaged crossings are missed: a lower bound)."""
    seller, buyer = _address(pred, "seller"), _address(pred, "buyer")
    return (seller is not None and same("text", _address(gold, "buyer"), seller)) or (
        buyer is not None and same("text", _address(gold, "seller"), buyer)
    )


def primary_verdict(lower_bounds: list[float]) -> str:
    """Set 2: shown if every one of the three v2 seeds' CI lower bounds is above 0."""
    return "shown" if len(lower_bounds) == 3 and all(lo > 0 for lo in lower_bounds) else "not shown"


def control_verdict(intervals: list[list[float]]) -> str:
    """Controls: a regression if any seed's interval lies entirely below 0; with fewer than the
    three v2 seeds and no regression seen, "incomplete"."""
    if any(hi < 0 for _, hi in intervals):
        return "regression"
    return "no regression" if len(intervals) == 3 else "incomplete"


def _jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def _json(path: Path) -> dict[str, Any] | None:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def _cell(run: str, name: str, results: Path) -> dict[str, Any] | None:
    before_path = results / run / f"predictions_{name}.jsonl"
    after_path = results / f"{run}_taxfix" / f"predictions_{name}.jsonl"
    if not before_path.exists() or not after_path.exists():
        return None
    record = json.loads((results / run / f"run_{name}.json").read_text(encoding="utf-8"))
    gold = {}
    for row in _jsonl(Path(record["data"]))[: record["items"]]:
        inv = row["invoice"]
        gold[row["id"]] = inv if isinstance(inv, dict) else json.loads(inv)
    before = {r["id"]: parse_output(r.get("output")).data for r in _jsonl(before_path)}
    after = {r["id"]: parse_output(r.get("output")).data for r in _jsonl(after_path)}
    classes = Counter(classify(g, before.get(i), after.get(i)) for i, g in gold.items())
    wrong_ids = [
        i for i, g in gold.items() if classify(g, before.get(i), after.get(i)) == "wrong_repair"
    ]
    cmp = _json(results / "comparisons" / f"{run}_taxfix__vs__{run}__{name}.json")
    diff = cmp["difference"] if cmp else {}
    return {
        "n": len(gold),
        **{c: classes[c] for c in CLASSES},
        "wrong_repair_addresses_crossed": sum(
            addresses_crossed(gold[i], before.get(i)) for i in wrong_ids
        ),
        "wrong_repair_ids": wrong_ids,
        "tax_swaps_before": sum(tax_swapped(g, before.get(i)) for i, g in gold.items()),
        "tax_swaps_after": sum(tax_swapped(g, after.get(i)) for i, g in gold.items()),
        "field_accuracy_difference": diff.get("field_accuracy"),
        "fully_correct_difference": diff.get("fully_correct"),
    }


def _mean_std(values: list[float]) -> dict[str, float | None]:
    if not values:
        return {"mean": None, "std": None}
    return {
        "mean": statistics.fmean(values),
        "std": statistics.stdev(values) if len(values) > 1 else None,
    }


def _ratios(results: Path, suffix: str) -> list[float]:
    out = []
    for run in RUNS:
        if run.startswith(V2_PREFIX):
            name = f"{run}{suffix}__vs__{TEACHER}{suffix}__{PRIMARY_SET}.json"
            cmp = _json(results / "comparisons" / name)
            if cmp:
                out.append(cmp["ratio"]["field_accuracy"]["estimate"])
    return out


def verdicts(cells: dict[str, dict[str, Any]], results: Path) -> dict[str, Any]:
    """The pre-registered verdicts, for the sets present in `cells`."""
    out: dict[str, Any] = {"post_hoc_note": POST_HOC, "caveat": CAVEAT}

    def diffs(name: str) -> list[dict[str, Any]]:
        return [
            c["field_accuracy_difference"]
            for key, c in cells.items()
            if key.startswith(V2_PREFIX)
            and key.endswith(f"/{name}")
            and c["field_accuracy_difference"]
        ]

    if any(k.endswith(f"/{PRIMARY_SET}") for k in cells):
        d = diffs(PRIMARY_SET)
        out["primary_set2_post_hoc"] = {
            "rule": "every v2 seed: field accuracy (taxfix - raw) 95% CI lower bound > 0",
            "lower_bounds": [x["ci95"][0] for x in d],
            "verdict": primary_verdict([x["ci95"][0] for x in d]),
        }
        out["student_teacher_ratio_set2"] = {
            "raw": _mean_std(_ratios(results, "")),
            "both_repaired": _mean_std(_ratios(results, "_taxfix")),
        }
    for name in CONTROL_SETS:
        if any(k.endswith(f"/{name}") for k in cells):
            d = diffs(name)
            out[f"control_{name}"] = {
                "rule": "regression if any v2 seed's field-accuracy interval lies entirely below 0",
                "intervals": [x["ci95"] for x in d],
                "verdict": control_verdict([x["ci95"] for x in d]),
            }
    out["wrong_repairs_total"] = sum(c["wrong_repair"] for c in cells.values())
    return out


def _fmt(cell: dict[str, Any] | None) -> str:
    return (
        "n/a"
        if not cell
        else f"{cell['estimate']:+.4f} [{cell['ci95'][0]:+.4f}, {cell['ci95'][1]:+.4f}]"
    )


def render_markdown(summary: dict[str, Any]) -> str:
    lines = [
        "| run / set | n | correct | wrong (addresses crossed) | neutral "
        "| tax swaps before → after | Δ field accuracy [95% CI] |",
        "|---|---|---|---|---|---|---|",
    ]
    for key, c in summary["cells"].items():
        lines.append(
            f"| {key} | {c['n']} | {c['correct_repair']} | {c['wrong_repair']} "
            f"({c['wrong_repair_addresses_crossed']}) | "
            f"{c['neutral_repair']} | {c['tax_swaps_before']} → {c['tax_swaps_after']} | "
            f"{_fmt(c['field_accuracy_difference'])} |"
        )
    v = summary["verdicts"]
    lines.append("")
    for key, val in v.items():
        if isinstance(val, dict) and "verdict" in val:
            lines.append(f"- **{key}**: {val['verdict']} ({val['rule']})")
    ratio = v.get("student_teacher_ratio_set2")
    if ratio:
        for kind in ("raw", "both_repaired"):
            r = ratio[kind]
            if r["mean"] is not None:
                std = "n/a" if r["std"] is None else f"{r['std']:.3f}"
                lines.append(
                    f"- student/teacher field accuracy, set 2, {kind}: {r['mean']:.3f} ± {std}"
                )
    lines += [f"- wrong repairs, all runs and sets: {v['wrong_repairs_total']}"]
    for path, g in summary.get("gold_check", {}).items():
        lines.append(
            f"- gold check {path}: fired on gold {g['fired_on_gold']}/{g['n']}; after crossing "
            f"repaired {g['repaired_after_crossing']}/{g['crossable']}, "
            f"wrongly {g['repaired_wrongly_after_crossing']}"
        )
    lines.append("")
    lines += [f"_{v['post_hoc_note']}_", "", f"_{v['caveat']}_", ""]
    return "\n".join(lines)


@app.command()
def main(
    runs: Annotated[list[str] | None, typer.Option("--run", help="Run (repeatable).")] = None,
    data_set: Annotated[list[str] | None, typer.Option("--set", help="Set (repeatable).")] = None,
    results: Annotated[Path, typer.Option(help="Results root.")] = Path("results"),
    out_dir: Annotated[Path, typer.Option(help="Output folder.")] = Path("results/taxfix"),
    gold_files: Annotated[
        list[Path] | None,
        typer.Option("--gold-check", help="Gold JSONL to run gold_check on (val files only)."),
    ] = None,
    config: Annotated[
        Path | None, typer.Option(help="Unused: rules are fixed in the spec.")
    ] = None,
    seed: Annotated[int | None, typer.Option(help="Unused: deterministic.")] = None,
) -> None:
    """Write summary.json and summary.md for the repaired runs."""
    del config, seed
    sets = data_set or ["test", "test_handmade", PRIMARY_SET]
    cells = {}
    for run in runs or RUNS:
        for name in sets:
            cell = _cell(run, name, results)
            if cell is not None:
                cells[f"{run}/{name}"] = cell
    summary = {"runs": runs or RUNS, "sets": sets, "cells": cells}
    summary["verdicts"] = verdicts(cells, results)
    table = load_postal_counties()
    summary["gold_check"] = {p.as_posix(): gold_check(_jsonl(p), table) for p in gold_files or []}
    out_dir.mkdir(parents=True, exist_ok=True)
    text = json.dumps(summary, ensure_ascii=False, indent=1) + "\n"
    (out_dir / "summary.json").write_text(text, encoding="utf-8", newline="\n")
    md = render_markdown(summary)
    (out_dir / "summary.md").write_text(md, encoding="utf-8", newline="\n")
    # The console may not be UTF-8 (Windows cp1250): never let printing fail the report.
    sys.stdout.reconfigure(errors="replace")  # type: ignore[union-attr]
    typer.echo(md)


if __name__ == "__main__":
    app()
