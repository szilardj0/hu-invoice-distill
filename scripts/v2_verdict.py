"""Pre-registered v2 verdicts (docs/superpowers/specs/2026-12-16-v2-training-data-design.md, 4).

Reads the paired-bootstrap comparison files written by `make compare` and applies
`hu_invoice.verdict.verdict`:

- primary: each v2 run vs its v1 seed on `test_external2`, `difference.line_items_f1`,
  threshold 0, strict;
- replication: v1 and v2 vs the teacher on `test_external2`, `ratio.field_accuracy`,
  threshold 0.95, non-strict (one verdict per arm);
- secondary: the other difference metrics (v2 vs v1) and the scanned/unscanned breakdown;
- post hoc (labelled): v2 vs v1 on `test` and `test_handmade`, when those files exist.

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
POST_HOC_SETS = ("test", "test_handmade")
METRICS = ("json_validity", "field_accuracy", "line_items_f1", "fully_correct", "consistency")
SECONDARY_METRICS = tuple(m for m in METRICS if m != "line_items_f1")
PRIMARY_THRESHOLD = 0.0
REPLICATION_THRESHOLD = 0.95

app = typer.Typer(add_completion=False, help=__doc__)


class MissingFileError(Exception):
    """A required input file does not exist."""


def v1_run(seed: int) -> str:
    return f"qwen3.5-2b_s{seed}_datefmt"


def v2_run(seed: int) -> str:
    return f"qwen3.5-2b_v2_s{seed}"


def mean_std(values: list[float]) -> dict[str, float | None]:
    """Mean and sample standard deviation (ddof=1; None for a single value)."""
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

    def comparison(
        self, cand: str, base: str, set_name: str, required: bool = True
    ) -> dict[str, Any] | None:
        path = self.results / "comparisons" / f"{cand}__vs__{base}__{set_name}.json"
        return self.read(path, required)


def _entry(seed: int, cand: str, base: str, kind: str, metric: str, cmp: dict[str, Any]) -> Any:
    cell = cmp[kind][metric]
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
        assert cmp is not None
        entries.append(_entry(seed, v2_run(seed), v1_run(seed), "difference", "line_items_f1", cmp))
    out = _summarize(entries, PRIMARY_THRESHOLD, strict=True)
    return {"metric": "difference.line_items_f1", "set": SET2, **out}


def replication(reader: Reader) -> dict[str, Any]:
    arms: dict[str, Any] = {}
    for arm, run in (("v1", v1_run), ("v2", v2_run)):
        entries = []
        for seed in SEEDS:
            cmp = reader.comparison(run(seed), TEACHER, SET2)
            assert cmp is not None
            entries.append(_entry(seed, run(seed), TEACHER, "ratio", "field_accuracy", cmp))
        arms[arm] = _summarize(entries, REPLICATION_THRESHOLD, strict=False)
    return {"metric": "ratio.field_accuracy", "set": SET2, "arms": arms}


def _difference_table(
    reader: Reader, set_name: str, metrics: tuple[str, ...], required: bool
) -> dict[str, Any] | None:
    cmps = []
    for seed in SEEDS:
        cmp = reader.comparison(v2_run(seed), v1_run(seed), set_name, required)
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
    return {
        "n": cell["n"],
        "field_accuracy": cell["field_accuracy"],
        "line_items_f1": cell["line_items"]["f1"],
    }


def scanned_breakdown(reader: Reader) -> dict[str, Any]:
    runs: dict[str, Any] = {}
    for arm, run in (("v1", v1_run), ("v2", v2_run)):
        for seed in SEEDS:
            name = run(seed)
            metrics = reader.read(reader.results / name / f"metrics_{SET2}.json")
            assert metrics is not None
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
                for metric in ("field_accuracy", "line_items_f1")
            }
            for label in labels
            if all(label in r["scanned"] for r in members)
        }
    return {"set": SET2, "runs": runs, "arm_mean_std": arms}


def build(results: Path, seed: int, config: str | None) -> dict[str, Any]:
    reader = Reader(results)
    prim = primary(reader)
    repl = replication(reader)
    secondary = {
        "set": SET2,
        "comparison": "v2 vs v1, difference",
        "metrics": _difference_table(reader, SET2, SECONDARY_METRICS, required=True),
        "scanned_breakdown": scanned_breakdown(reader),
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
        "secondary": secondary,
        "post_hoc": {"labelled_post_hoc": True, "sets": post_hoc},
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
    except MissingFileError as exc:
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
