"""Serving variants of a trained run for the Phase 7 accuracy ablations (SPEC §9).

    q4km    results/<run>_q4km/   Q4_K_M GGUF quantized from the run's merged 16-bit model
    nojson  results/<run>_nojson/ the run's own GGUF, decoded without the JSON-schema constraint

Each variant gets an export.json (q4km only) and a serve.yaml, so `make predict-set` serves it
like any trained run (`nojson` with SERVE_RUN=<run>, since it reuses the run's GGUF).
"""

import hashlib
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Annotated, Any

import typer
import yaml

app = typer.Typer(no_args_is_help=True, add_completion=False)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def variant_serve(
    base: dict[str, Any], variant_id: str, alias: str, **changes: Any
) -> dict[str, Any]:
    """The run's serve.yaml with a new name, the served alias and the given field changes."""
    out = {**base, "name": variant_id, "model": alias, **changes}
    return out


def _write_serve(path: Path, header: str, serve: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as fh:
        fh.write(header)
        yaml.safe_dump(serve, fh, allow_unicode=True, sort_keys=False)


def _base(results: Path, run_id: str) -> dict[str, Any]:
    data: dict[str, Any] = yaml.safe_load((results / run_id / "serve.yaml").read_text("utf-8"))
    return data


@app.command()
def q4km(
    run_id: Annotated[str, typer.Option(help="Trained run in results/<run_id>/.")],
    llama_src: Annotated[Path, typer.Option(help="llama.cpp source (convert script).")] = Path(
        "~/llm/llama.cpp-src"
    ),
    llama_bin: Annotated[Path, typer.Option(help="llama.cpp binaries (llama-quantize).")] = Path(
        "~/llm/llama.cpp"
    ),
    config: Annotated[Path | None, typer.Option(help="Unused, recorded (CLAUDE.md).")] = None,
    seed: Annotated[int | None, typer.Option(help="Unused: conversion is deterministic.")] = None,
    results: Annotated[Path, typer.Option(help="Results root.")] = Path("results"),
) -> None:
    """Quantize a run's merged model to Q4_K_M (via a temporary F16 GGUF)."""
    del config, seed
    log = json.loads((results / run_id / "train_log.json").read_text(encoding="utf-8"))
    merged = Path(log["merged_model"])
    out = merged.parent / f"{run_id}-Q4_K_M.gguf"
    src, binaries = llama_src.expanduser(), llama_bin.expanduser()
    if not out.exists():
        with tempfile.TemporaryDirectory(dir=merged.parent) as tmp:
            f16 = Path(tmp) / "f16.gguf"
            env = {**os.environ, "PYTHONPATH": str(src / "gguf-py"), "NO_LOCAL_GGUF": ""}
            convert = [sys.executable, str(src / "convert_hf_to_gguf.py"), str(merged)]
            subprocess.run(
                [*convert, "--outtype", "f16", "--outfile", str(f16)], check=True, env=env
            )
            subprocess.run(
                [str(binaries / "llama-quantize"), str(f16), str(out), "Q4_K_M"], check=True
            )
    variant = f"{run_id}_q4km"
    sha = _sha256(out)
    base = _base(results, run_id)
    serve = variant_serve(base, variant, variant, cache_salt=f"gguf={sha} server_args=")
    _write_serve(
        results / variant / "serve.yaml",
        f"# {run_id} quantized to Q4_K_M from its merged model (scripts/bench_variants.py q4km).\n",
        serve,
    )
    (results / variant / "export.json").write_text(
        json.dumps({"gguf": out.as_posix(), "sha256": sha, "server_args": []}, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    typer.echo(f"{out} and {results / variant / 'serve.yaml'}")


@app.command()
def nojson(
    run_id: Annotated[str, typer.Option(help="Trained run in results/<run_id>/.")],
    config: Annotated[Path | None, typer.Option(help="Unused, recorded (CLAUDE.md).")] = None,
    seed: Annotated[int | None, typer.Option(help="Unused.")] = None,
    results: Annotated[Path, typer.Option(help="Results root.")] = Path("results"),
) -> None:
    """Serve the run's own GGUF without the JSON-schema constraint (same alias as the run)."""
    del config, seed
    variant = f"{run_id}_nojson"
    serve = variant_serve(
        _base(results, run_id), variant, run_id, structured_output=False, date_format=False
    )
    _write_serve(
        results / variant / "serve.yaml",
        f"# {run_id} without JSON-schema-constrained decoding (scripts/bench_variants.py nojson);\n"
        f"# serve with SERVE_RUN={run_id}.\n",
        serve,
    )
    typer.echo(results / variant / "serve.yaml")


if __name__ == "__main__":
    app()
