"""Latency, throughput, energy and cost benchmarks (SPEC §9).

    run      time one endpoint (a llama-server student or the API teacher) at one concurrency;
             writes results/bench/<label>.json with every request's latency and output
    summary  join the runs, the teacher's token counts and the price assumptions into
             results/bench/summary.json (cost per 1,000 invoices, criteria of the design doc)

Every timed call bypasses the disk cache (fresh cache dir and salt), and warm-up requests use
another set so the server's prompt cache never holds a timed item. Students are served by
scripts/with_llama_server.sh, one server start per run (scripts/bench.sh drives it all).
"""

import contextlib
import hashlib
import json
import platform
import statistics
import subprocess
import tempfile
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from pathlib import Path
from typing import Annotated, Any

import typer
import yaml

from hu_invoice.bench import (
    api_cost_per_1k,
    energy_wh_per_1k,
    gpu_cost_per_1k,
    latency_summary,
    subset_ids,
    throughput,
)
from hu_invoice.config import TeacherConfig, load_config
from hu_invoice.evaluate import evaluate
from hu_invoice.generator.cli import confirm_spend
from hu_invoice.prompts import PROMPT_VERSION, build_messages, response_format
from hu_invoice.teacher import Teacher

app = typer.Typer(no_args_is_help=True, add_completion=False)


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    with path.open(encoding="utf-8") as fh:
        return [json.loads(line) for line in fh if line.strip()]


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as fh:
        fh.write(json.dumps(data, ensure_ascii=False, indent=2) + "\n")


def _shell(command: list[str]) -> str:
    try:
        out = subprocess.run(command, capture_output=True, text=True, timeout=30, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return (out.stdout or out.stderr).strip()


def hardware() -> dict[str, Any]:
    """CPU, RAM and GPU of this machine, as far as the OS tools report them."""
    info: dict[str, Any] = {"platform": platform.platform(), "cpu": platform.processor()}
    if platform.system() == "Windows":
        ps = "powershell", "-NoProfile", "-Command"
        info["cpu"] = _shell([*ps, "(Get-CimInstance Win32_Processor).Name"]) or info["cpu"]
        info["cpu_cores"] = _shell([*ps, "(Get-CimInstance Win32_Processor).NumberOfCores"])
        info["cpu_threads"] = _shell(
            [*ps, "(Get-CimInstance Win32_Processor).NumberOfLogicalProcessors"]
        )
        ram = _shell([*ps, "(Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory"])
        info["ram_gb"] = round(int(ram) / 2**30, 1) if ram.isdigit() else None
    info["gpu"] = _shell(
        ["nvidia-smi", "--query-gpu=name,memory.total,driver_version", "--format=csv,noheader"]
    )
    return info


class PowerSampler:
    """Samples the GPU board power (nvidia-smi) once a second in a background thread."""

    def __init__(self) -> None:
        self.samples: list[float] = []
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._loop, daemon=True)

    def _loop(self) -> None:
        while not self._stop.is_set():
            text = _shell(["nvidia-smi", "--query-gpu=power.draw", "--format=csv,noheader,nounits"])
            with contextlib.suppress(ValueError, IndexError):
                self.samples.append(float(text.splitlines()[0]))
            self._stop.wait(1.0)

    def __enter__(self) -> "PowerSampler":
        self._thread.start()
        return self

    def __exit__(self, *exc: object) -> None:
        self._stop.set()
        self._thread.join()


def _uncached(cfg: TeacherConfig, cache_dir: Path) -> Teacher:
    salt = f"{cfg.cache_salt or ''} bench={uuid.uuid4().hex}"
    return Teacher(cfg.model_copy(update={"cache_dir": cache_dir, "cache_salt": salt}))


def _metrics(gold: list[dict[str, Any]], records: list[dict[str, Any]]) -> dict[str, Any]:
    metrics, _ = evaluate(gold, [{"id": r["id"], "output": r["output"]} for r in records])
    return {
        "n": metrics["n"],
        "json_validity": metrics["json_validity"],
        "field_accuracy": metrics["field_accuracy"],
        "line_items_f1": metrics["line_items"]["f1"],
        "fully_correct": metrics["fully_correct"],
    }


@app.command()
def run(
    model_config: Annotated[Path, typer.Option(help="Endpoint config (serve.yaml or teacher).")],
    label: Annotated[str, typer.Option(help="Output name: results/bench/<label>.json.")],
    concurrency: Annotated[int, typer.Option(min=1, help="Requests in flight.")] = 1,
    subset_only: Annotated[
        bool, typer.Option("--subset-only", help="Time only the seeded subset (CPU, teacher).")
    ] = False,
    power: Annotated[bool, typer.Option("--power", help="Sample GPU board power.")] = False,
    backend: Annotated[str, typer.Option(help="Free-text description of the serving setup.")] = "",
    config: Annotated[Path, typer.Option(help="Benchmark config.")] = Path("configs/bench.yaml"),
    seed: Annotated[int | None, typer.Option(help="Override the config's subset seed.")] = None,
    out_dir: Annotated[Path, typer.Option(help="Output folder.")] = Path("results/bench"),
    yes: Annotated[bool, typer.Option("--yes", help="Skip the cost confirmation.")] = False,
) -> None:
    """Time every request of one run; record latency, tokens, power and the outputs' accuracy."""
    bench = yaml.safe_load(config.read_text(encoding="utf-8"))
    seed = bench["seed"] if seed is None else seed
    cfg = load_config(model_config, TeacherConfig).model_copy(update={"concurrency": concurrency})
    data = Path(bench["data"])
    rows = _read_jsonl(data)
    subset = subset_ids([r["id"] for r in rows], bench["subset_n"], seed)
    if subset_only:
        keep = set(subset)
        rows = [r for r in rows if r["id"] in keep]
    warm = _read_jsonl(Path(bench["warmup_data"]))[: max(bench["warmup_n"], concurrency)]
    extra = {"response_format": response_format(cfg.date_format)} if cfg.structured_output else None
    max_tokens = int(cfg.params.get("max_tokens", 2000))
    chars = sum(len(m["content"]) for r in rows[:5] for m in build_messages(r["text"])) / 5
    confirm_spend(cfg, len(rows) + len(warm), chars, max_tokens, yes)

    def timed(client: Teacher, row: dict[str, Any]) -> dict[str, Any]:
        start = time.perf_counter()
        c = client.complete(build_messages(row["text"]), extra)
        elapsed = time.perf_counter() - start
        return {
            "id": row["id"],
            "latency_s": round(elapsed, 4),
            "prompt_tokens": c.prompt_tokens,
            "completion_tokens": c.completion_tokens,
            "finish_reason": c.finish_reason,
            "cached": c.cached,
            "output": c.text,
        }

    sampler = PowerSampler() if power else None
    with (
        tempfile.TemporaryDirectory() as tmp,
        ThreadPoolExecutor(max_workers=concurrency) as pool,
    ):
        warm_client = _uncached(cfg, Path(tmp) / "warm")
        list(pool.map(lambda r: timed(warm_client, r), warm))
        client = _uncached(cfg, Path(tmp) / "timed")
        with sampler or contextlib.nullcontext():
            start = time.perf_counter()
            records = list(pool.map(lambda r: timed(client, r), rows))
            wall = time.perf_counter() - start
    if any(r["cached"] for r in records):
        raise typer.BadParameter("a timed request came from the cache")

    gold = {r["id"]: r for r in _read_jsonl(data)}
    lat = [r["latency_s"] for r in records]
    sub = [r for r in records if r["id"] in set(subset)]
    completion = sum(r["completion_tokens"] for r in records)
    result: dict[str, Any] = {
        "label": label,
        "backend": backend,
        "model_config": model_config.as_posix(),
        "model_config_sha256": _sha256(model_config),
        "model": cfg.model,
        "cache_salt": cfg.cache_salt,
        "structured_output": cfg.structured_output,
        "prompt_version": PROMPT_VERSION,
        "data": data.as_posix(),
        "data_sha256": _sha256(data),
        "seed": seed,
        "concurrency": concurrency,
        "subset_only": subset_only,
        "n": len(records),
        "wall_s": round(wall, 3),
        "throughput_per_s": throughput(len(records), wall),
        "latency": latency_summary(lat),
        "latency_subset": latency_summary([r["latency_s"] for r in sub]),
        "mean_prompt_tokens": sum(r["prompt_tokens"] for r in records) / len(records),
        "mean_completion_tokens": completion / len(records),
        "completion_tokens_per_s": completion / wall,
        "accuracy": _metrics([gold[r["id"]] for r in records], records),
        "accuracy_subset": _metrics([gold[r["id"]] for r in sub], sub),
        "hardware": hardware(),
        "time": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "subset_ids": subset,
        "requests": records,
    }
    if sampler and sampler.samples:
        watts = sum(sampler.samples) / len(sampler.samples)
        result["gpu_power"] = {
            "mean_w": round(watts, 1),
            "samples": len(sampler.samples),
            "wh_per_1k": energy_wh_per_1k(watts, wall, len(records)),
        }
    _write_json(out_dir / f"{label}.json", result)
    lat_s = result["latency"]
    typer.echo(
        f"{label}: n={len(records)} wall={wall:.1f}s {result['throughput_per_s']:.3f}/s "
        f"p50={lat_s['p50_s']:.2f}s p95={lat_s['p95_s']:.2f}s"
    )


def _load(out_dir: Path, label: str) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((out_dir / f"{label}.json").read_text(encoding="utf-8"))
    return data


ABLATION_METRICS = ("json_validity", "field_accuracy", "line_items_f1", "fully_correct")


def _mean_std(values: list[float]) -> dict[str, float | None]:
    if not values:
        return {"mean": None, "std": None}
    std = statistics.stdev(values) if len(values) > 1 else None
    return {"mean": statistics.fmean(values), "std": std}


def ablations(bench: dict[str, Any], results: Path) -> dict[str, Any]:
    """Variant minus shipped run per seed (paired bootstrap files of `make compare`), mean ± std."""
    spec = bench.get("ablation") or {}
    out: dict[str, Any] = {}
    for variant in spec.get("variants", []):
        for set_name in spec.get("sets", []):
            per_seed: list[dict[str, Any]] = []
            for run in spec.get("runs", []):
                path = results / "comparisons" / f"{run}_{variant}__vs__{run}__{set_name}.json"
                if not path.exists():
                    continue
                cmp = json.loads(path.read_text(encoding="utf-8"))
                cell = {m: cmp["difference"][m] for m in ABLATION_METRICS}
                cand = cmp["b"]
                per_seed.append(
                    {
                        "run": run,
                        "difference": cell,
                        "variant_field_accuracy": cand.get("field_accuracy"),
                        "file": path.as_posix(),
                    }
                )
            out[f"{variant}/{set_name}"] = {
                "seeds": len(per_seed),
                "difference_mean_std": {
                    m: _mean_std([p["difference"][m]["estimate"] for p in per_seed])
                    for m in ABLATION_METRICS
                },
                "per_seed": per_seed,
            }
    return out


def _fmt(value: float | None, digits: int = 3) -> str:
    return "n/a" if value is None else f"{value:.{digits}f}"


def render_markdown(summary: dict[str, Any]) -> str:
    """The summary's tables as markdown (for docs/decisions.md and the README)."""
    lines = [
        "| run | items | concurrency | throughput /s | p50 s | p95 s | p50 s (50) | p95 s (50) |"
    ]
    lines.append("|---|---|---|---|---|---|---|---|")
    for label, r in summary["runs"].items():
        lines.append(
            f"| {label} | {r['n']} | {r['concurrency']} | {_fmt(r['throughput_per_s'])} | "
            f"{_fmt(r['p50_s'], 2)} | {_fmt(r['p95_s'], 2)} | {_fmt(r['subset_p50_s'], 2)} | "
            f"{_fmt(r['subset_p95_s'], 2)} |"
        )
    t, st = summary["teacher"], summary["student"]
    lines += [
        "",
        "| cost per 1,000 invoices | USD |",
        "|---|---|",
        f"| teacher (API list price) | {_fmt(t['usd_per_1k'], 4)} |",
        f"| student, rented GPU at ${st['gpu_rental']['usd_per_hour']}/h | "
        f"{_fmt(st['usd_per_1k'], 4)} |",
        f"| student, rented GPU at ${st['gpu_rental']['usd_per_hour_low']}/h | "
        f"{_fmt(st['usd_per_1k_low_price'], 4)} |",
    ]
    abl = summary.get("ablations") or {}
    if abl:
        lines += [
            "",
            "| variant / set | seeds | Δ JSON valid | Δ field acc. | Δ line-item F1 "
            "| Δ fully correct |",
        ]
        lines.append("|---|---|---|---|---|---|")
        for key, a in abl.items():
            d = a["difference_mean_std"]
            cells = " | ".join(
                f"{_fmt(d[m]['mean'], 4)} ± {_fmt(d[m]['std'], 4)}" for m in ABLATION_METRICS
            )
            lines.append(f"| {key} | {a['seeds']} | {cells} |")
    return "\n".join(lines) + "\n"


@app.command()
def summary(
    config: Annotated[Path, typer.Option(help="Benchmark config.")] = Path("configs/bench.yaml"),
    seed: Annotated[int | None, typer.Option(help="Recorded only.")] = None,
    out_dir: Annotated[Path, typer.Option(help="Folder of the runs.")] = Path("results/bench"),
    results: Annotated[Path, typer.Option(help="Results root.")] = Path("results"),
) -> None:
    """Cost per 1,000 invoices, latency table and the design doc's criteria."""
    bench = yaml.safe_load(config.read_text(encoding="utf-8"))
    teacher_cfg = load_config(Path(bench["teacher_config"]), TeacherConfig)
    stem = Path(bench["data"]).stem
    preds = _read_jsonl(results / bench["teacher_run"] / f"predictions_{stem}.jsonl")
    mean_in = sum(p["prompt_tokens"] for p in preds) / len(preds)
    mean_out = sum(p["completion_tokens"] for p in preds) / len(preds)
    price = teacher_cfg.billed_price
    teacher_cost = api_cost_per_1k(mean_in, mean_out, price.input, price.output)

    runs = {p.stem: _load(out_dir, p.stem) for p in sorted(out_dir.glob("*.json"))}
    runs.pop("summary", None)
    gpu_runs = {k: v for k, v in runs.items() if k.startswith("gpu_")}
    best = max(gpu_runs.values(), key=lambda r: r["throughput_per_s"])
    rent = bench["gpu_rental"]
    student_cost = gpu_cost_per_1k(Decimal(rent["usd_per_hour"]), best["throughput_per_s"])
    student_cost_low = gpu_cost_per_1k(Decimal(rent["usd_per_hour_low"]), best["throughput_per_s"])
    teacher_run = runs.get("teacher_c1")
    gpu_c1 = gpu_runs.get("gpu_q8_c1")
    cpu = {k: v for k, v in runs.items() if k.startswith("cpu_")}

    table = {
        label: {
            "n": r["n"],
            "concurrency": r["concurrency"],
            "throughput_per_s": round(r["throughput_per_s"], 4),
            "p50_s": round(r["latency"]["p50_s"], 3),
            "p95_s": round(r["latency"]["p95_s"], 3),
            "subset_p50_s": round(r["latency_subset"]["p50_s"], 3),
            "subset_p95_s": round(r["latency_subset"]["p95_s"], 3),
            "completion_tokens_per_s": round(r["completion_tokens_per_s"], 1),
            "accuracy_subset": r["accuracy_subset"],
            "gpu_power": r.get("gpu_power"),
        }
        for label, r in runs.items()
    }
    criteria: dict[str, Any] = {
        "cost": {
            "rule": "student cost per 1,000 < 5% of the teacher's",
            "ratio": float(student_cost / teacher_cost),
            "ratio_low_price": float(student_cost_low / teacher_cost),
            "met": student_cost < teacher_cost * Decimal("0.05"),
        }
    }
    if teacher_run and gpu_c1:
        t, s = teacher_run["latency_subset"], gpu_c1["latency_subset"]
        criteria["latency"] = {
            "rule": "student GPU p50 and p95 at concurrency 1 below the teacher's, same 50 items",
            "student_p50_s": s["p50_s"],
            "student_p95_s": s["p95_s"],
            "teacher_p50_s": t["p50_s"],
            "teacher_p95_s": t["p95_s"],
            "met": s["p50_s"] < t["p50_s"] and s["p95_s"] < t["p95_s"],
        }
    if cpu:
        criteria["runs_on_cpu"] = {
            "rule": "the CPU run completes all subset items; accuracy and latency reported",
            "runs": {
                k: {
                    "completed": v["n"],
                    "of": len(v["subset_ids"]),
                    "p50_s": v["latency"]["p50_s"],
                    "p95_s": v["latency"]["p95_s"],
                    "accuracy": v["accuracy"],
                    "energy_wh_per_1k_tdp_bound": energy_wh_per_1k(
                        bench["cpu_tdp_w"], v["wall_s"], v["n"]
                    ),
                }
                for k, v in cpu.items()
            },
            "gpu_accuracy_same_items": gpu_c1["accuracy_subset"] if gpu_c1 else None,
            "met": all(v["n"] == len(v["subset_ids"]) for v in cpu.values()),
            "hardware": next(iter(cpu.values()))["hardware"],
        }
    _write_json(
        out_dir / "summary.json",
        {
            "seed": seed,
            "config": config.as_posix(),
            "teacher": {
                "run": bench["teacher_run"],
                "set": stem,
                "n": len(preds),
                "mean_prompt_tokens": mean_in,
                "mean_completion_tokens": mean_out,
                "usd_per_m_input": str(price.input),
                "usd_per_m_output": str(price.output),
                "price_note": "Groq list price recorded 2026-12-12 "
                "(configs/teacher/extract_groq.yaml)",
                "usd_per_1k": float(teacher_cost),
            },
            "student": {
                "run_for_cost": best["label"],
                "throughput_per_s": best["throughput_per_s"],
                "gpu_rental": rent,
                "usd_per_1k": float(student_cost),
                "usd_per_1k_low_price": float(student_cost_low),
                "gpu_energy_wh_per_1k": (best.get("gpu_power") or {}).get("wh_per_1k"),
            },
            "criteria": criteria,
            "runs": table,
            "ablations": ablations(bench, results),
        },
    )
    written = json.loads((out_dir / "summary.json").read_text(encoding="utf-8"))
    (out_dir / "summary.md").write_text(render_markdown(written), encoding="utf-8", newline="\n")
    typer.echo(json.dumps(criteria, indent=1, default=str)[:2000])


if __name__ == "__main__":
    app()
