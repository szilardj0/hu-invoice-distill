"""Run a model over a test set and score it (SPEC §8).

`predict` sends the shared extraction prompt to any OpenAI-compatible endpoint (the teacher on
a free tier, a student on the local llama-server) and writes raw outputs; `score` turns them
into metrics. Calls are cached on disk, so an interrupted run resumes when rerun.

    results/<run_id>/predictions_<set>.jsonl   raw outputs, one per test item
    results/<run_id>/run_<set>.json            model config, prompt version, data hash, shots
    results/<run_id>/metrics_<set>.json        written by `score`
"""

import hashlib
import json
import random
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Annotated, Any

import typer
import yaml

from hu_invoice.config import TeacherConfig, load_config
from hu_invoice.evaluate import Score, evaluate, paired_comparison
from hu_invoice.generator.cli import confirm_spend
from hu_invoice.generator.io import write_jsonl
from hu_invoice.prompts import PROMPT_VERSION, build_messages, response_format
from hu_invoice.teacher import Completion, Teacher, TeacherError

app = typer.Typer(no_args_is_help=True, add_completion=False)


@app.callback()
def main() -> None:
    """Batch inference and scoring for any model backend."""


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    with path.open(encoding="utf-8") as fh:
        return [json.loads(line) for line in fh if line.strip()]


def _write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as fh:
        fh.write(json.dumps(data, ensure_ascii=False, indent=2) + "\n")


def typical_completion(cfg: TeacherConfig) -> int | None:
    """Mean completion tokens of this model's earlier calls in the cost log, if any."""
    if not cfg.cost_log.exists():
        return None
    with cfg.cost_log.open(encoding="utf-8") as fh:
        tokens = [
            e["completion_tokens"]
            for e in map(json.loads, filter(str.strip, fh))
            if e.get("model") == cfg.model
        ]
    return round(sum(tokens) / len(tokens)) if tokens else None


def parse_params(pairs: list[str]) -> dict[str, Any]:
    """["temperature=1", "reasoning_effort=medium"] -> {"temperature": 1, ...} (YAML values)."""
    out: dict[str, Any] = {}
    for pair in pairs:
        key, sep, value = pair.partition("=")
        if not sep or not key.strip():
            raise typer.BadParameter(f"expected KEY=VALUE, got {pair!r}")
        out[key.strip()] = yaml.safe_load(value)
    return out


def pick_shots(train: list[dict[str, Any]], k: int, seed: int) -> list[dict[str, Any]]:
    """k clean training examples from different template families, the same for every input."""
    if k == 0:
        return []
    clean = [r for r in train if r.get("split") == "train" and not r.get("noise_ops")]
    random.Random(f"shots:{seed}").shuffle(clean)
    shots: list[dict[str, Any]] = []
    families: set[str] = set()
    for row in clean:  # one per family first, then fill up
        if row["family"] not in families:
            shots.append(row)
            families.add(row["family"])
        if len(shots) == k:
            return shots
    rest = [r for r in clean if r not in shots]
    shots += rest[: k - len(shots)]
    if len(shots) < k:
        raise typer.BadParameter(f"only {len(shots)} clean training examples for {k} shots")
    return shots


@app.command()
def predict(
    model_config: Annotated[Path, typer.Option(help="Model endpoint config YAML.")],
    data: Annotated[Path, typer.Option(help="Test set JSONL (rows with id, text, invoice).")],
    run_id: Annotated[str, typer.Option(help="Results go to results/<run_id>/.")],
    shots: Annotated[int, typer.Option(min=0, help="Few-shot examples from train.")] = 0,
    train: Annotated[Path, typer.Option(help="Train split, the only few-shot source.")] = Path(
        "data/train/train.jsonl"
    ),
    limit: Annotated[int, typer.Option(min=0, help="First N items only (0: all).")] = 0,
    param: Annotated[
        list[str] | None,
        typer.Option(help="Override a request param, KEY=VALUE (YAML value); repeatable."),
    ] = None,
    seed: Annotated[int | None, typer.Option(help="Override the config's seed.")] = None,
    results: Annotated[Path, typer.Option(help="Results root.")] = Path("results"),
    yes: Annotated[bool, typer.Option("--yes", help="Skip the cost confirmation.")] = False,
) -> None:
    """Send every test item through the shared prompt and save the raw outputs."""
    cfg = load_config(model_config, TeacherConfig)
    if seed is not None:
        cfg = cfg.model_copy(update={"seed": seed})
    if param:
        cfg = cfg.model_copy(update={"params": {**cfg.params, **parse_params(param)}})
    if data.resolve().parent == train.resolve().parent:
        raise typer.BadParameter("predict runs on a test or val set, not on the train split")
    rows = read_jsonl(data)[: limit or None]
    examples = pick_shots(read_jsonl(train), shots, cfg.seed) if shots else []
    requests = [build_messages(r["text"], examples) for r in rows]

    extra = {"response_format": response_format(cfg.date_format)} if cfg.structured_output else None
    client = Teacher(cfg)
    uncached = [m for m in requests if not client.is_cached(m, extra)]
    chars = sum(len(x["content"]) for m in uncached for x in m) / max(len(uncached), 1)
    if extra:  # the endpoint adds the schema to the prompt
        chars += len(json.dumps(extra, ensure_ascii=False))
    max_tokens = int(cfg.params.get("max_tokens", 2000))
    confirm_spend(cfg, len(uncached), chars, max_tokens, yes, typical_completion(cfg))

    out_dir = results / run_id
    done: list[dict[str, Any]] = []
    stopped = ""
    with ThreadPoolExecutor(max_workers=cfg.concurrency) as pool:
        futures = [pool.submit(client.complete, m, extra) for m in requests]
        for row, future in zip(rows, futures, strict=True):
            try:
                c: Completion = future.result()
            except TeacherError as exc:
                stopped = str(exc)
                pool.shutdown(cancel_futures=True)
                break
            done.append(
                {
                    "id": row["id"],
                    "output": c.text,
                    "finish_reason": c.finish_reason,
                    "prompt_tokens": c.prompt_tokens,
                    "completion_tokens": c.completion_tokens,
                    "cached": c.cached,
                }
            )
            if len(done) % 25 == 0:
                typer.echo(f"{len(done)}/{len(rows)}")

    write_jsonl(out_dir / f"predictions_{data.stem}.jsonl", done)
    _write_json(
        out_dir / f"run_{data.stem}.json",
        {
            "model": cfg.model_dump(mode="json"),
            "prompt_version": PROMPT_VERSION,
            "data": data.as_posix(),
            "data_sha256": hashlib.sha256(data.read_bytes()).hexdigest(),
            "items": len(rows),
            "completed": len(done),
            "shots": shots,
            "shot_ids": [r["id"] for r in examples],
            "seed": cfg.seed,
            "stopped_early": stopped or None,
        },
    )
    typer.echo(f"{len(done)}/{len(rows)} predictions in {out_dir}")
    if stopped:
        typer.echo(f"Stopped early: {stopped}\nRerun the same command to resume.", err=True)
        raise typer.Exit(code=1)


def _scored(run_dir: Path, name: str) -> tuple[dict[str, Any], dict[str, Any], list[Score]]:
    """A run's record, metrics and per-invoice scores on one set (run_<name>.json)."""
    run_file = run_dir / f"run_{name}.json"
    if not run_file.exists():
        raise typer.BadParameter(f"no {run_file}")
    run = json.loads(run_file.read_text(encoding="utf-8"))
    data = Path(run["data"])
    if hashlib.sha256(data.read_bytes()).hexdigest() != run["data_sha256"]:
        raise typer.BadParameter(f"{data} changed since {run_dir.name} predicted it")
    gold = read_jsonl(data)[: run["items"]]
    metrics, scores = evaluate(gold, read_jsonl(run_dir / f"predictions_{name}.jsonl"))
    return run, metrics, scores


def _complete(run: dict[str, Any]) -> bool:
    return bool(run["completed"] == run["items"] and not run["stopped_early"])


@app.command()
def score(
    run_id: Annotated[str, typer.Option(help="Run to score: results/<run_id>/.")],
    seed: Annotated[int | None, typer.Option(help="Unused: scoring is deterministic.")] = None,
    results: Annotated[Path, typer.Option(help="Results root.")] = Path("results"),
) -> None:
    """Score every predictions_<set>.jsonl of a run against the test set it was made from."""
    del seed  # every CLI takes --seed (CLAUDE.md); bootstrap intervals use a fixed seed
    run_dir = results / run_id
    runs = sorted(run_dir.glob("run_*.json"))
    if not runs:
        raise typer.BadParameter(f"no run_*.json in {run_dir}")
    for run_file in runs:
        name = run_file.stem.removeprefix("run_")
        run, metrics, _ = _scored(run_dir, name)
        # A partial run (stopped by a quota) counts missing items as failures: flag it loudly.
        complete = _complete(run)
        metrics = {
            "run_id": run_id,
            "set": name,
            "model": run["model"]["model"],
            "complete": complete,
            **metrics,
        }
        _write_json(run_dir / f"metrics_{name}.json", metrics)
        flag = "" if complete else f" INCOMPLETE ({run['completed']}/{run['items']}, rerun predict)"
        typer.echo(
            f"{name}{flag}: n={metrics['n']} valid={metrics['json_validity']} "
            f"fields={metrics['field_accuracy']} items_f1={metrics['line_items']['f1']} "
            f"fully_correct={metrics['fully_correct']}"
        )


@app.command()
def compare(
    baseline: Annotated[str, typer.Option(help="Reference run, e.g. the teacher.")],
    candidate: Annotated[str, typer.Option(help="Run compared with it, e.g. a student.")],
    data_set: Annotated[
        str,
        typer.Option(
            "--set", help="Set both runs predicted: test, test_handmade, test_external2, val."
        ),
    ],
    seed: Annotated[int | None, typer.Option(help="Bootstrap seed (default 0).")] = None,
    results: Annotated[Path, typer.Option(help="Results root.")] = Path("results"),
) -> None:
    """Paired comparison of two runs on one set: differences and ratios (candidate / baseline)
    of the headline metrics with bootstrap intervals, and McNemar's test on fully-correct
    invoices. Written to results/comparisons/."""
    run_a, _, scores_a = _scored(results / baseline, data_set)
    run_b, _, scores_b = _scored(results / candidate, data_set)
    if (run_a["data_sha256"], run_a["items"]) != (run_b["data_sha256"], run_b["items"]):
        raise typer.BadParameter(f"{baseline} and {candidate} predicted different data")
    for run, rid in ((run_a, baseline), (run_b, candidate)):
        if not _complete(run):
            raise typer.BadParameter(f"{rid} is incomplete on {data_set}: rerun predict")
    boot_seed = 0 if seed is None else seed
    out = {
        "baseline": baseline,
        "candidate": candidate,
        "set": data_set,
        "seed": boot_seed,
        **paired_comparison(scores_a, scores_b, seed=boot_seed),
    }
    _write_json(results / "comparisons" / f"{candidate}__vs__{baseline}__{data_set}.json", out)
    for key in ("field_accuracy", "fully_correct"):
        ratio, diff = out["ratio"][key], out["difference"][key]
        typer.echo(
            f"{key}: {out['b'][key]} vs {out['a'][key]}; ratio {ratio['estimate']} "
            f"{ratio['ci95']}, difference {diff['estimate']} {diff['ci95']}"
        )
    typer.echo(
        f"fully correct only in {baseline}: {out['fully_correct_only_a']}, only in "
        f"{candidate}: {out['fully_correct_only_b']}, McNemar p={out['mcnemar_p']}"
    )


if __name__ == "__main__":
    app()
