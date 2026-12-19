"""Pre-registered v2 verdicts (docs/superpowers/specs/2026-12-16-v2-training-data-design.md, 4).

Reads the paired-bootstrap comparison files written by `make compare` and applies
`hu_invoice.verdict.verdict`:

- primary: each v2 run vs its v1 seed on `test_external2`, `difference.line_items_f1`,
  threshold 0, strict;
- replication: v1 and v2 vs the teacher on `test_external2`, `ratio.field_accuracy`,
  threshold 0.95, non-strict (one verdict per arm);
- secondary: the other difference metrics (v2 vs v1) and the scanned/unscanned breakdown;
- secondary regression check: v2 vs v1 on the synthetic `test` set (required);
- secondary, targeted (what the v2 data was built to fix): item `vat_rate` accuracy, line
  VAT-rate mismatch counts, and seller/buyer swap counts, per arm (mean +- std over seeds,
  teacher single value), overall and per scanned/pdf group; plus the absolute per-arm table;
- post hoc (labelled): v2 vs v1 on `test_handmade`, when its files exist.

The ci95_low mean/std in the output summarise per-seed lower bounds, not a CI of the mean.

    uv run python scripts/v2_verdict.py
"""

from __future__ import annotations

import hashlib
import json
import statistics
from pathlib import Path
from typing import Annotated, Any

import typer

from hu_invoice.verdict import verdict

SEEDS = (20261215, 20261216, 20261217)
TEACHER = "teacher_gptoss120b_v2"
SET2 = "test_external2"
SYNTHETIC_SET = "test"
POST_HOC_SETS = ("test_handmade",)
METRICS = ("json_validity", "field_accuracy", "line_items_f1", "fully_correct", "consistency")
OPTIONAL_CELL_METRICS = ("hallucination_rate", "fully_correct", "consistency")
SECONDARY_METRICS = tuple(m for m in METRICS if m != "line_items_f1")
PRIMARY_THRESHOLD = 0.0
REPLICATION_THRESHOLD = 0.95

app = typer.Typer(add_completion=False, help=__doc__)


class InputError(Exception):
    """An input file is missing or unusable."""


class MissingFileError(InputError):
    """A required input file does not exist."""


def v1_run(seed: int) -> str:
    return f"qwen3.5-2b_s{seed}_datefmt"


def v2_run(seed: int) -> str:
    return f"qwen3.5-2b_v2_s{seed}"


ABSOLUTE_METRICS = (
    "json_validity",
    "field_accuracy",
    "line_items_f1",
    "fully_correct",
    "consistency",
    "hallucination_rate",
    "vat_rate_accuracy",
)
SWAP = "seller and buyer swapped"
EXEMPTION = "VAT percentage read as an exemption code"


def arm_runs() -> dict[str, list[tuple[int | None, str]]]:
    """Arm -> [(seed, run id)]; the teacher is one run without a seed."""
    return {
        "v1": [(seed, v1_run(seed)) for seed in SEEDS],
        "v2": [(seed, v2_run(seed)) for seed in SEEDS],
        "teacher": [(None, TEACHER)],
    }


def mean_std(values: list[Any]) -> dict[str, float | None]:
    """Mean and sample standard deviation (ddof=1; None for a single value)."""
    if any(v is None for v in values):
        return {"mean": None, "std": None}
    return {
        "mean": statistics.fmean(values),
        "std": statistics.stdev(values) if len(values) > 1 else None,
    }


class Reader:
    """Reads JSON inputs and remembers each one's sha256."""

    def __init__(self, results: Path) -> None:
        self.results = results
        self.files: dict[str, str] = {}

    def read(self, path: Path, required: bool = True) -> dict[str, Any] | None:
        if not path.is_file():
            if required:
                raise MissingFileError(f"required input file not found: {path}")
            return None
        data = path.read_bytes()
        self.files[path.as_posix()] = hashlib.sha256(data).hexdigest()
        loaded: dict[str, Any] = json.loads(data.decode("utf-8"))
        return loaded

    def comparison(self, cand: str, base: str, set_name: str) -> dict[str, Any]:
        """A comparison file that must exist."""
        path = self.results / "comparisons" / f"{cand}__vs__{base}__{set_name}.json"
        data = self.read(path, required=True)
        if data is None:
            raise MissingFileError(f"required input file not found: {path}")
        return data

    def optional_comparison(self, cand: str, base: str, set_name: str) -> dict[str, Any] | None:
        path = self.results / "comparisons" / f"{cand}__vs__{base}__{set_name}.json"
        return self.read(path, required=False)


def _entry(seed: int, cand: str, base: str, kind: str, metric: str, cmp: dict[str, Any]) -> Any:
    cell = cmp[kind][metric]
    if cell is None or cell.get("ci95") is None:  # e.g. a ratio against a zero baseline
        return {
            "seed": seed,
            "candidate": cand,
            "baseline": base,
            "estimate": None,
            "ci95_low": None,
            "ci95_high": None,
        }
    low, high = cell["ci95"]
    return {
        "seed": seed,
        "candidate": cand,
        "baseline": base,
        "estimate": cell["estimate"],
        "ci95_low": low,
        "ci95_high": high,
    }


def _summarize(entries: list[dict[str, Any]], threshold: float, strict: bool) -> dict[str, Any]:
    estimates = [e["estimate"] for e in entries]
    lows = [e["ci95_low"] for e in entries]
    if any(v is None for v in estimates + lows):
        bad = [e["seed"] for e in entries if e["estimate"] is None or e["ci95_low"] is None]
        raise InputError(
            f"null estimate or interval in a verdict metric (candidate {entries[0]['candidate']}"
            f" vs {entries[0]['baseline']}, seeds {bad}): the verdict cannot be computed"
        )
    return {
        "threshold": threshold,
        "strict": strict,
        "per_seed": entries,
        "estimate": mean_std(estimates),
        "ci95_low": mean_std(lows),
        "verdict": verdict(estimates, lows, threshold, strict),
    }


def primary(reader: Reader) -> dict[str, Any]:
    entries = []
    for seed in SEEDS:
        cmp = reader.comparison(v2_run(seed), v1_run(seed), SET2)
        entries.append(_entry(seed, v2_run(seed), v1_run(seed), "difference", "line_items_f1", cmp))
    out = _summarize(entries, PRIMARY_THRESHOLD, strict=True)
    return {"metric": "difference.line_items_f1", "set": SET2, **out}


def replication(reader: Reader) -> dict[str, Any]:
    arms: dict[str, Any] = {}
    for arm, run in (("v1", v1_run), ("v2", v2_run)):
        entries = []
        for seed in SEEDS:
            cmp = reader.comparison(run(seed), TEACHER, SET2)
            entries.append(_entry(seed, run(seed), TEACHER, "ratio", "field_accuracy", cmp))
        arms[arm] = _summarize(entries, REPLICATION_THRESHOLD, strict=False)
    return {"metric": "ratio.field_accuracy", "set": SET2, "arms": arms}


def _difference_table(
    reader: Reader, set_name: str, metrics: tuple[str, ...], required: bool
) -> dict[str, Any] | None:
    cmps = []
    for seed in SEEDS:
        if required:
            cmp: dict[str, Any] | None = reader.comparison(v2_run(seed), v1_run(seed), set_name)
        else:
            cmp = reader.optional_comparison(v2_run(seed), v1_run(seed), set_name)
        if cmp is None:
            return None
        cmps.append(cmp)
    table: dict[str, Any] = {}
    for metric in metrics:
        entries = [
            _entry(seed, v2_run(seed), v1_run(seed), "difference", metric, cmp)
            for seed, cmp in zip(SEEDS, cmps, strict=True)
        ]
        table[metric] = {
            "per_seed": entries,
            "estimate": mean_std([e["estimate"] for e in entries]),
            "ci95_low": mean_std([e["ci95_low"] for e in entries]),
        }
    return table


def _breakdown_cell(cell: dict[str, Any]) -> dict[str, Any]:
    out = {
        "n": cell["n"],
        "field_accuracy": cell["field_accuracy"],
        "line_items_f1": cell["line_items"]["f1"],
    }
    for key in OPTIONAL_CELL_METRICS:
        if key in cell:
            out[key] = cell[key]
    return out


def scanned_breakdown(reader: Reader) -> dict[str, Any]:
    runs: dict[str, Any] = {}
    for arm, run in (("v1", v1_run), ("v2", v2_run)):
        for seed in SEEDS:
            name = run(seed)
            metrics = reader.read(reader.results / name / f"metrics_{SET2}.json")
            runs[name] = {
                "arm": arm,
                "seed": seed,
                "scanned": {
                    k: _breakdown_cell(v) for k, v in metrics["breakdowns"]["scanned"].items()
                },
            }
    arms: dict[str, Any] = {}
    for arm in ("v1", "v2"):
        members = [r for r in runs.values() if r["arm"] == arm]
        labels = sorted({k for r in members for k in r["scanned"]})
        arms[arm] = {
            label: {
                metric: mean_std([r["scanned"][label][metric] for r in members])
                for metric in ("field_accuracy", "line_items_f1", *OPTIONAL_CELL_METRICS)
                if all(metric in r["scanned"][label] for r in members)
            }
            for label in labels
            if all(label in r["scanned"] for r in members)
        }
    return {"set": SET2, "runs": runs, "arm_mean_std": arms}


def _metric_values(m: dict[str, Any]) -> dict[str, Any]:
    """The absolute metrics of one metrics file (or one breakdown cell)."""
    return {
        "json_validity": m["json_validity"],
        "field_accuracy": m["field_accuracy"],
        "line_items_f1": m["line_items"]["f1"],
        "fully_correct": m.get("fully_correct"),
        "consistency": m.get("consistency"),
        "hallucination_rate": m.get("hallucination_rate"),
        "vat_rate_accuracy": m["per_item_field"]["vat_rate"],
    }


def _arm_summary(per_run: list[dict[str, Any]]) -> dict[str, Any]:
    keys = per_run[0].keys()
    return {k: mean_std([r[k] for r in per_run]) for k in keys}


def absolute_table(reader: Reader) -> dict[str, Any]:
    """Mean +- std per arm of the headline metrics on set 2, read from the metrics files."""
    arms: dict[str, Any] = {}
    for arm, runs in arm_runs().items():
        per_run = {}
        for _, run in runs:
            metrics = reader.read(reader.results / run / f"metrics_{SET2}.json")
            assert metrics is not None
            per_run[run] = _metric_values(metrics)
        arms[arm] = {
            "runs": per_run,
            "mean_std": _arm_summary(list(per_run.values())),
        }
    return {"set": SET2, "arms": arms}


def _error_counts(analysis: dict[str, Any], run: str) -> dict[str, Any]:
    """Swap / exemption / VAT-line counts of one error-analysis file, overall and per group."""
    if analysis["counted"] != analysis["failed"]:
        raise InputError(f"error analysis of {run} counts a sample, not all failures")

    def cell(categories: dict[str, int], mismatches: int, lines: int) -> dict[str, Any]:
        return {
            "swaps": categories.get(SWAP, 0),
            "vat_exemption_misreads": categories.get(EXEMPTION, 0),
            "vat_rate_line_mismatches": mismatches,
            "gold_lines": lines,
        }

    overall = cell(
        analysis["categories"], analysis["vat_rate_line_mismatches"], analysis["gold_lines"]
    )
    groups = {
        g: cell(c["categories"], c["vat_rate_line_mismatches"], c["gold_lines"])
        for g, c in analysis["by_scanned"].items()
    }
    return {"overall": overall, "scanned": groups}


def targeted_secondaries(reader: Reader) -> dict[str, Any]:
    """vat_rate accuracy, line VAT-rate mismatches and seller/buyer swaps, per arm and group.

    Accuracy comes from the metrics files; the counts come from `scripts/error_analysis.py`
    output (`make error-analysis`), which counts invoices (swaps, exemption misreads) and gold
    lines (VAT-rate mismatches) exactly from the predictions, with the same matching the vat_rate
    metric uses. `vat_exemption_misreads` counts invoices with a "%" rate read as an exemption.
    """
    arms: dict[str, Any] = {}
    for arm, runs in arm_runs().items():
        per_run: dict[str, Any] = {}
        for seed, run in runs:
            metrics = reader.read(reader.results / run / f"metrics_{SET2}.json")
            analysis = reader.read(reader.results / "error_analysis" / f"{run}__{SET2}.json")
            assert metrics is not None and analysis is not None
            counts = _error_counts(analysis, run)
            cells = {"overall": counts["overall"], **counts["scanned"]}
            accuracy = {"overall": metrics["per_item_field"]["vat_rate"]}
            for g, cellm in metrics["breakdowns"]["scanned"].items():
                accuracy[g] = cellm["per_item_field"]["vat_rate"]
            per_run[run] = {
                "seed": seed,
                "groups": {
                    g: {"vat_rate_accuracy": accuracy[g], **cells[g]}
                    for g in cells
                    if g in accuracy
                },
            }
        members = list(per_run.values())
        labels = sorted(set.intersection(*(set(m["groups"]) for m in members)))
        arms[arm] = {
            "runs": per_run,
            "mean_std": {
                g: {
                    k: mean_std([m["groups"][g][k] for m in members])
                    for k in members[0]["groups"][g]
                }
                for g in labels
            },
        }
    return {"set": SET2, "arms": arms}


def build(results: Path, seed: int, config: str | None) -> dict[str, Any]:
    reader = Reader(results)
    prim = primary(reader)
    repl = replication(reader)
    secondary = {
        "set": SET2,
        "comparison": "v2 vs v1, difference",
        "metrics": _difference_table(reader, SET2, SECONDARY_METRICS, required=True),
        "scanned_breakdown": scanned_breakdown(reader),
        "targeted": targeted_secondaries(reader),
        "synthetic_test": {
            "set": SYNTHETIC_SET,
            "comparison": "v2 vs v1, difference (regression check)",
            "metrics": _difference_table(reader, SYNTHETIC_SET, METRICS, required=True),
        },
    }
    post_hoc: dict[str, Any] = {}
    for set_name in POST_HOC_SETS:
        table = _difference_table(reader, set_name, METRICS, required=False)
        post_hoc[set_name] = (
            {"comparison": "v2 vs v1, difference", "metrics": table}
            if table is not None
            else {"available": False}
        )
    return {
        "seed": seed,
        "config": config,
        "seeds": list(SEEDS),
        "primary": prim,
        "replication": repl,
        "absolute": absolute_table(reader),
        "secondary": secondary,
        "post_hoc": {"labelled_post_hoc": True, "sets": post_hoc},
        "note": (
            "ci95_low mean/std summarise the per-seed lower bounds; they are not a confidence "
            "interval of the mean. Std is the sample std (ddof=1) over seeds."
        ),
        "files_read": dict(sorted(reader.files.items())),
    }


@app.command()
def main(
    config: Annotated[Path | None, typer.Option(help="Accepted and recorded; unused.")] = None,
    seed: Annotated[int, typer.Option(help="Recorded in the output; nothing is random.")] = 0,
    results: Annotated[Path, typer.Option(help="Results directory.")] = Path("results"),
    out: Annotated[Path | None, typer.Option(help="Output file.")] = None,
) -> None:
    try:
        report = build(results, seed, str(config) if config else None)
    except InputError as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(1) from exc
    target = out or results / "verdicts" / "v2.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    typer.echo(f"primary: {report['primary']['verdict']}")
    for arm, summary in report["replication"]["arms"].items():
        typer.echo(f"replication {arm}: {summary['verdict']}")
    typer.echo(f"-> {target}")


if __name__ == "__main__":
    app()
