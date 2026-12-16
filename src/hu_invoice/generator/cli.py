"""Data generation CLI: `python -m hu_invoice.generator.cli gen-records ...`."""

import hashlib
import json
import random
import re
from collections import Counter
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from pathlib import Path
from typing import Annotated, Any

import typer

from hu_invoice.config import (
    DataConfig,
    GenerationConfig,
    NoiseConfig,
    OcrNoiseConfig,
    TeacherConfig,
    load_config,
)
from hu_invoice.generator.io import read_records, write_jsonl
from hu_invoice.generator.records import GeneratedRecord, generate_record, generate_records
from hu_invoice.generator.render import TEMPLATES, render
from hu_invoice.generator.splits import (
    SPLITS,
    apply_ocr,
    assign_splits,
    build_sample,
    template_pools,
)
from hu_invoice.generator.teacher_render import (
    PROMPT_VERSION,
    build_request,
    check_render,
    clean_text,
)
from hu_invoice.leakage import best_matches, shingles, similar_pairs
from hu_invoice.scan import ocr
from hu_invoice.teacher import Teacher, TeacherError, call_cost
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


# ---------------------------------------------------------------- teacher renders

_CALLS_NEEDING_CONFIRMATION = 100  # CLAUDE.md: ask before runs of more than 100 API calls
_CHARS_PER_TOKEN = 3.0  # rough, for Hungarian text; only used for the estimate


def confirm_spend(
    cfg: TeacherConfig,
    calls: int,
    prompt_chars: float,
    completion_tokens: int,
    yes: bool,
    typical_completion: int | None = None,
) -> None:
    """Print a cost estimate and ask for confirmation when a run makes more than 100 calls.

    The worst case bills every call its full max_tokens; with `typical_completion` (e.g. the
    mean of earlier calls) the expected cost is shown too. A run that bills nothing only prints.
    """
    if calls <= _CALLS_NEEDING_CONFIRMATION:
        return
    prompt_tokens = round(prompt_chars / _CHARS_PER_TOKEN)
    worst = call_cost(cfg.billed_price, calls * prompt_tokens, calls * completion_tokens)
    line = (
        f"{calls} uncached calls to {cfg.name} ({cfg.model} at {cfg.base_url}), "
        f"~{prompt_tokens} prompt + up to {completion_tokens} completion tokens each. "
    )
    if typical_completion is not None:
        expected = call_cost(cfg.billed_price, calls * prompt_tokens, calls * typical_completion)
        line += (
            f"Expected billed cost: ${expected:.2f} at ~{typical_completion} completion tokens "
            f"per call (worst case ${worst:.2f})."
        )
    else:
        line += f"Estimated billed cost: ${worst:.2f}."
    typer.echo(line)
    if not yes and worst > 0:  # a free (local) model costs nothing to run: no need to ask
        typer.confirm("Proceed?", abort=True)


def _reason_kind(problem: str) -> str:
    """Group reject reasons: 'missing:line_items[3].unit' -> 'missing:line_items[].unit'."""
    if problem.startswith("invented:"):
        return "invented"
    return re.sub(r"\[\d+\]", "[]", problem)


def _line_bucket(n: int) -> str:
    return "1" if n == 1 else "2-4" if n <= 4 else "5-9" if n <= 9 else "10+"


@app.command("teacher-render")
def teacher_render(
    config: Annotated[Path, typer.Option(help="Render teacher config YAML.")] = Path(
        "configs/teacher/render_local.yaml"
    ),
    seed: Annotated[int | None, typer.Option(help="Override the config's seed.")] = None,
    records: Annotated[Path, typer.Option(help="Ground-truth records JSONL.")] = Path(
        "data/raw_records/records.jsonl"
    ),
    n: Annotated[int, typer.Option("-n", help="Number of records to render.")] = 2000,
    attempts: Annotated[int, typer.Option(min=1, help="Tries per record before giving up.")] = 3,
    out: Annotated[Path, typer.Option(help="Output directory.")] = Path("data/teacher_renders"),
    yes: Annotated[bool, typer.Option("--yes", help="Skip the cost confirmation.")] = False,
) -> None:
    """Have the render teacher write free-form texts for N records; keep those that pass.

    Calls are cached, so an interrupted run resumes where it stopped when rerun.
    """
    cfg = load_config(config, TeacherConfig)
    if seed is not None:
        cfg = cfg.model_copy(update={"seed": seed})
    pool = list(read_records(records))
    chosen = [
        pool[i] for i in sorted(random.Random(cfg.seed).sample(range(len(pool)), min(n, len(pool))))
    ]
    teacher = Teacher(cfg)

    first = [build_request(r, cfg.seed) for r in chosen]
    uncached = [q for q in first if not teacher.is_cached(q.messages)]
    prompt_chars = sum(len(m["content"]) for q in uncached for m in q.messages) / max(
        len(uncached), 1
    )
    max_tokens = int(cfg.params.get("max_tokens", 2000))
    confirm_spend(cfg, len(uncached), prompt_chars, max_tokens, yes)

    def render_one(k: int) -> list[tuple[dict[str, Any], list[str]]]:
        """All attempts for one record, stopping at the first that passes."""
        record = chosen[k]
        tries = []
        for attempt in range(attempts):
            req = first[k] if attempt == 0 else build_request(record, cfg.seed, attempt)
            result = teacher.complete(req.messages)
            text = clean_text(result.text)
            problems = check_render(record.invoice, text, req.notes, result.finish_reason)
            row = {
                "id": record.record_id,
                "attempt": attempt,
                "style": req.style,
                "number_style": req.number_style,
                "date_style": req.date_style,
                "text": text,
            }
            tries.append((row, problems))
            if not problems:
                break
        return tries

    accepted: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []
    stats: dict[str, Counter[str]] = {k: Counter() for k in ("tried", "kept")}
    reasons: Counter[str] = Counter()
    stopped = ""
    # Records run concurrently (cfg.concurrency); results are collected in record order, so the
    # output does not depend on timing.
    with ThreadPoolExecutor(max_workers=cfg.concurrency) as executor:
        futures = [executor.submit(render_one, k) for k in range(len(chosen))]
        for k, future in enumerate(futures):
            try:
                tries = future.result()
            except TeacherError as exc:
                stopped = str(exc)
                executor.shutdown(cancel_futures=True)
                break
            record = chosen[k]
            bucket = f"lines {_line_bucket(len(record.invoice.line_items))}"
            for row, problems in tries:
                for key in (bucket, f"style {row['style']}", f"type {record.invoice.invoice_type}"):
                    stats["tried"][key] += 1
                    stats["kept"][key] += not problems
                if problems:
                    reasons.update(_reason_kind(p) for p in problems)
                    rejected.append({**row, "problems": problems})
                else:
                    accepted.append(row)
            if (k + 1) % 25 == 0:
                typer.echo(f"{k + 1}/{len(chosen)} records, {len(accepted)} kept")

    write_jsonl(out / "renders.jsonl", accepted)
    write_jsonl(out / "rejects.jsonl", rejected)
    tried = len(accepted) + len(rejected)
    manifest = {
        "teacher": cfg.model_dump(mode="json"),
        "prompt_version": PROMPT_VERSION,
        "records": records.as_posix(),
        "records_sha256": hashlib.sha256(records.read_bytes()).hexdigest(),
        "records_chosen": len(chosen),
        "attempts_per_record": attempts,
        "calls": tried,
        "kept": len(accepted),
        "keep_rate": round(len(accepted) / tried, 4) if tried else None,
        "keep_rate_by": {
            key: round(stats["kept"][key] / count, 4)
            for key, count in sorted(stats["tried"].items())
        },
        "reject_reasons": dict(reasons.most_common()),
        "stopped_early": stopped or None,
    }
    with (out / "MANIFEST.json").open("w", encoding="utf-8", newline="\n") as fh:
        fh.write(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
    typer.echo(f"Kept {len(accepted)} of {tried} teacher renders; wrote {out}")
    if stopped:
        typer.echo(f"Stopped early: {stopped}\nRerun the same command to resume.", err=True)
        raise typer.Exit(code=1)


# ---------------------------------------------------------------- splits and leakage


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    with path.open(encoding="utf-8") as fh:
        return [json.loads(line) for line in fh if line.strip()]


def _write_manifest(path: Path, manifest: dict[str, Any]) -> None:
    with path.open("w", encoding="utf-8", newline="\n") as fh:
        fh.write(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")


def _split_path(out_dir: Path, split: str) -> Path:
    return out_dir / split / f"{split}.jsonl"


def _teacher_rows(cfg: DataConfig) -> dict[str, dict[str, Any]]:
    """Accepted teacher renders by record id, after checking they came from these records."""
    renders = cfg.teacher_renders
    if not renders.exists():
        typer.echo(f"No teacher renders at {renders}: every sample is a template render.")
        return {}
    manifest = json.loads((renders.parent / "MANIFEST.json").read_text(encoding="utf-8"))
    if manifest["records_sha256"] != _sha256(cfg.records):
        raise typer.BadParameter(
            f"{renders} was rendered from a different {cfg.records}; rerun teacher-render"
        )
    return {row["id"]: row for row in _read_jsonl(renders)}


@app.command("gen-data")
def gen_data(
    config: Annotated[Path, typer.Option(help="Data split config YAML.")] = Path(
        "configs/data.yaml"
    ),
    seed: Annotated[int | None, typer.Option(help="Override the config's seed.")] = None,
) -> None:
    """Split records into train/val/test and write one sample per record as JSONL."""
    cfg = load_config(config, DataConfig)
    if seed is not None:
        cfg = cfg.model_copy(update={"seed": seed})
    noise_cfg = load_config(cfg.noise_config, NoiseConfig)
    records = list(read_records(cfg.records))
    split_of = assign_splits([r.record_id for r in records], cfg.val_size, cfg.test_size, cfg.seed)
    teacher = _teacher_rows(cfg)
    pools = template_pools(cfg.test_only_templates, cfg.extra_templates)
    ocr_cfg = load_config(cfg.ocr_config, OcrNoiseConfig) if cfg.ocr_config else None

    rows: dict[str, list[dict[str, Any]]] = {s: [] for s in SPLITS if s in cfg.write_splits}
    for record in records:
        split = split_of[record.record_id]
        if split not in rows:
            continue
        row = build_sample(
            record, split, teacher.get(record.record_id), pools, cfg, noise_cfg, ocr_cfg
        )
        # Template renders must show every label value; teacher renders were checked already.
        if row["source"] == "template":
            missing = missing_values(record.invoice, row.get("clean_text", row["text"]))
            if missing:
                raise typer.BadParameter(f"{record.record_id} / {row['template_id']}: {missing}")
        rows[split].append(row)

    ocr_counts: dict[str, Counter[str]] = {}
    if ocr_cfg is not None:
        run_ocr = partial(ocr, tesseract=ocr_cfg.tesseract_path, tessdata_dir=ocr_cfg.tessdata_dir)
        for split, split_rows in rows.items():
            ocr_counts[split] = apply_ocr(split_rows, ocr_cfg, run_ocr, noise_cfg)
            typer.echo(f"{split}: OCR {dict(ocr_counts[split])}")

    summary: dict[str, Any] = {}
    for split, split_rows in rows.items():
        path = _split_path(cfg.out_dir, split)
        write_jsonl(path, split_rows)
        summary[split] = {
            "n": len(split_rows),
            "sha256": _sha256(path),
            "by_source": dict(sorted(Counter(r["source"] for r in split_rows).items())),
            "by_family": dict(sorted(Counter(r["family"] for r in split_rows).items())),
            "unseen_layout": sum(r["unseen_layout"] for r in split_rows),
            "noisy": sum(bool(r["noise_ops"]) for r in split_rows),
            "currency": dict(sorted(Counter(r["invoice"]["currency"] for r in split_rows).items())),
        }
        if ocr_cfg is not None:
            summary[split]["by_treatment"] = dict(
                sorted(Counter(r["treatment"] for r in split_rows).items())
            )
            summary[split]["ocr_dropped"] = ocr_counts[split]["ocr_dropped"]
    manifest = {
        "config": config.as_posix(),
        "seed": cfg.seed,
        "config_sha256": hashlib.sha256(cfg.model_dump_json().encode("utf-8")).hexdigest(),
        "noise_config_sha256": hashlib.sha256(noise_cfg.model_dump_json().encode()).hexdigest(),
        "records_sha256": _sha256(cfg.records),
        "teacher_renders_sha256": _sha256(cfg.teacher_renders) if teacher else None,
        "test_only_templates": sorted(cfg.test_only_templates),
        "splits": summary,
    }
    if ocr_cfg is not None:
        manifest["extra_templates"] = list(cfg.extra_templates)
        manifest["ocr_config_sha256"] = hashlib.sha256(
            ocr_cfg.model_dump_json().encode()
        ).hexdigest()
    _write_manifest(cfg.out_dir / "MANIFEST_splits.json", manifest)
    typer.echo(
        ", ".join(f"{s}: {v['n']}" for s, v in summary.items())
        + f"; wrote {cfg.out_dir / 'MANIFEST_splits.json'}"
    )


def _invoice_key(row: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(row["invoice"], sort_keys=True).encode()).hexdigest()


@app.command("check-leakage")
def check_leakage(
    config: Annotated[Path, typer.Option(help="Data split config YAML.")] = Path(
        "configs/data.yaml"
    ),
    seed: Annotated[int | None, typer.Option(help="Unused: the check is deterministic.")] = None,
) -> None:
    """Fail if any test item shares a record or gold label with train/val, or its text is a
    near duplicate (character n-gram Jaccard >= threshold) of a train/val text."""
    del seed  # every CLI takes --seed (CLAUDE.md); nothing here is random
    cfg = load_config(config, DataConfig)
    lk = cfg.leakage
    seen = [r for s in ("train", "val") for r in _read_jsonl(_split_path(cfg.out_dir, s))]
    test_sets = {"test": cfg.test_path or _split_path(cfg.out_dir, "test")}
    for extra in lk.extra_test_sets:
        if extra.exists():
            test_sets[extra.stem] = extra
        else:
            typer.echo(f"Skipping {extra}: not built.")

    seen_records = {r["record_id"] for r in seen}
    seen_labels = {_invoice_key(r) for r in seen}
    corpus = [shingles(r["text"], lk.shingle_size) for r in seen]
    report: dict[str, Any] = {
        "config": config.as_posix(),
        "leakage": lk.model_dump(mode="json"),
        "train_val_items": len(seen),
        # Training refuses a train file other than the one this check saw (train.py).
        "checked_splits": {
            s: {
                "path": _split_path(cfg.out_dir, s).as_posix(),
                "sha256": _sha256(_split_path(cfg.out_dir, s)),
            }
            for s in ("train", "val")
        },
        "test_sets": {},
    }
    failed = False
    for name, path in test_sets.items():
        tests = _read_jsonl(path)
        shared_records = sorted(
            r["id"] for r in tests if r.get("record_id", r["id"]) in seen_records
        )
        shared_labels = sorted(r["id"] for r in tests if _invoice_key(r) in seen_labels)
        pairs = similar_pairs(
            [shingles(r["text"], lk.shingle_size) for r in tests], corpus, lk.report_threshold
        )
        best = best_matches(pairs)
        over = [p for p in best.values() if p.similarity >= lk.threshold]
        top = sorted(best.values(), key=lambda p: -p.similarity)[:10]
        report["test_sets"][name] = {
            "path": path.as_posix(),
            "sha256": _sha256(path),
            "items": len(tests),
            "shared_records": shared_records,
            "shared_labels": shared_labels,
            "over_threshold": len(over),
            f"items_at_or_above_{lk.report_threshold}": len(best),
            "max_similarity": round(top[0].similarity, 4) if top else None,
            "closest": [
                {
                    "test": tests[p.query]["id"],
                    "train_val": seen[p.match]["id"],
                    "similarity": round(p.similarity, 4),
                }
                for p in top
            ],
        }
        bad = bool(shared_records or shared_labels or over)
        failed |= bad
        top_sim = f"{top[0].similarity:.3f}" if top else f"< {lk.report_threshold}"
        typer.echo(
            f"{'FAIL' if bad else 'ok'}  {name}: {len(tests)} items, "
            f"{len(shared_records)} shared records, {len(shared_labels)} shared labels, "
            f"{len(over)} near duplicates (>= {lk.threshold}); max similarity {top_sim}"
        )
    report["passed"] = not failed
    _write_manifest(cfg.out_dir / "MANIFEST_leakage.json", report)
    if failed:
        raise typer.Exit(code=1)


if __name__ == "__main__":
    app()
