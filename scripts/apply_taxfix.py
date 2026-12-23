"""Apply the tax-number repair to a run's predictions: results/<run>_taxfix/.

The sibling run has the same predictions with `output` replaced only where the rule fired, and
the same run files plus a "postprocess" record, so `hu_invoice.infer score` and `make compare`
handle it unchanged. See docs/superpowers/specs/2026-12-23-taxfix-design.md.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from pathlib import Path
from typing import Annotated, Any

import typer

from hu_invoice.postal_county import load_postal_counties
from hu_invoice.postprocess import repair_output

app = typer.Typer(add_completion=False)


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def _table_sha256(table: Mapping[str, int]) -> str:
    text = json.dumps(dict(sorted(table.items())), separators=(",", ":"))
    return hashlib.sha256(text.encode()).hexdigest()


def apply_run(
    run_dir: Path, out_dir: Path, sets: list[str], table: Mapping[str, int]
) -> dict[str, list[str]]:
    """Write the repaired sibling run for each set; return the repaired ids per set."""
    out_dir.mkdir(parents=True, exist_ok=True)
    repaired: dict[str, list[str]] = {}
    for name in sets:
        rows, ids = [], []
        for row in _read_jsonl(run_dir / f"predictions_{name}.jsonl"):
            output, changed = repair_output(row.get("output"), table)
            if changed:
                row = {**row, "output": output}
                ids.append(row["id"])
            rows.append(row)
        text = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows)
        (out_dir / f"predictions_{name}.jsonl").write_text(text, encoding="utf-8", newline="\n")
        record = json.loads((run_dir / f"run_{name}.json").read_text(encoding="utf-8"))
        record.pop("postprocess", None)
        record["postprocess"] = {
            "name": "taxfix",
            "source_run": run_dir.name,
            "table_sha256": _table_sha256(table),
            "repaired_ids": ids,
        }
        (out_dir / f"run_{name}.json").write_text(
            json.dumps(record, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n"
        )
        repaired[name] = ids
    return repaired


@app.command()
def main(
    run_id: Annotated[str, typer.Option(help="Run to repair: results/<run_id>/.")],
    data_set: Annotated[
        list[str] | None,
        typer.Option("--set", help="Set name (repeatable); default: every predictions_*.jsonl."),
    ] = None,
    results: Annotated[Path, typer.Option(help="Results root.")] = Path("results"),
    config: Annotated[Path | None, typer.Option(help="Unused: the rule has no parameters.")] = None,
    seed: Annotated[int | None, typer.Option(help="Unused: the rule is deterministic.")] = None,
) -> None:
    """Write results/<run_id>_taxfix/ with the tax-number repair applied."""
    del config, seed
    run_dir = results / run_id
    sets = data_set or sorted(
        p.stem.removeprefix("predictions_") for p in run_dir.glob("predictions_*.jsonl")
    )
    repaired = apply_run(run_dir, results / f"{run_id}_taxfix", sets, load_postal_counties())
    for name, ids in repaired.items():
        typer.echo(f"{run_id} {name}: {len(ids)} repaired")


if __name__ == "__main__":
    app()
