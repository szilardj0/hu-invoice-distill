"""Fine-tune a student with LoRA or QLoRA (SPEC §7).

The student learns to answer the shared extraction prompt (prompts.py: the same system prompt
and user turn every model gets at inference) with the gold JSON. Loss is on the answer only.

    results/<run_id>/train_config.yaml   the resolved config (seed included)
    results/<run_id>/train_log.json      data, token counts, loss curve, runtime, versions
    results/<run_id>/adapter/            LoRA weights (git-ignored; published on the HF Hub)
    <artifacts_dir>/<run_id>/merged/     merged 16-bit model, the input of export-gguf

Needs the GPU dependency group: `uv sync --group train`.
"""

import hashlib
import json
import os
import random
import subprocess
import sys
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Any, Protocol

import typer
import yaml

from hu_invoice.config import TrainConfig, load_config
from hu_invoice.prompts import PROMPT_VERSION, Message, assistant_message, build_messages

app = typer.Typer(no_args_is_help=True, add_completion=False)


@app.callback()
def main() -> None:
    """Student fine-tuning."""


# ---------------------------------------------------------------- data (pure)


def select_rows(
    rows: Sequence[Mapping[str, Any]], size: int | None, include_noisy: bool, seed: int
) -> list[Mapping[str, Any]]:
    """Training rows: a seeded shuffle, cut to `size`. The same seed gives nested subsets
    (the first 500 of the 2k subset), which keeps the size ablation a fair comparison.

    Without noise (ablation 4) the same records are kept with their clean text, so the
    ablation changes only the noise, not which or how many invoices are learned from.
    """
    pool = sorted(rows, key=lambda r: str(r["id"]))
    random.Random(f"train-subset:{seed}").shuffle(pool)
    if size is not None and size > len(pool):
        raise ValueError(f"train_size {size} is more than the {len(pool)} rows available")
    chosen = pool if size is None else pool[:size]
    if include_noisy:
        return chosen
    clean: list[Mapping[str, Any]] = []
    for row in chosen:
        if row.get("noise_ops"):
            if "clean_text" not in row:
                raise ValueError(f"noisy row {row['id']!r} has no clean_text")
            row = {**row, "text": row["clean_text"]}
        clean.append(row)
    return clean


class ChatTokenizer(Protocol):
    def apply_chat_template(self, conversation: list[Message], **kwargs: Any) -> Any: ...


def _token_ids(output: Any) -> list[int]:
    """apply_chat_template returns a list of ids or, in newer versions, a dict-like encoding."""
    if isinstance(output, Mapping) or hasattr(output, "keys"):
        output = output["input_ids"]
    return [int(t) for t in output]


@dataclass(frozen=True)
class Example:
    input_ids: list[int]
    completion_mask: list[int]  # 1 on the answer tokens, the only ones in the loss

    @property
    def answer_tokens(self) -> int:
        return sum(self.completion_mask)


def encode(
    tokenizer: ChatTokenizer, row: Mapping[str, Any], template_kwargs: Mapping[str, Any]
) -> Example:
    """Tokenize prompt + gold answer with the model's chat template, as inference renders it.

    The prompt alone (with the generation prompt) must be a prefix of prompt + answer;
    otherwise the student would train on a context it never sees at inference.
    """
    prompt = build_messages(str(row["text"]))
    full = [*prompt, assistant_message(row["invoice"])]
    prompt_ids = _token_ids(
        tokenizer.apply_chat_template(
            prompt, add_generation_prompt=True, tokenize=True, **template_kwargs
        )
    )
    full_ids = _token_ids(
        tokenizer.apply_chat_template(
            full, add_generation_prompt=False, tokenize=True, **template_kwargs
        )
    )
    if full_ids[: len(prompt_ids)] != prompt_ids:
        raise ValueError(
            f"{row['id']}: the chat template renders the prompt differently when the answer "
            "follows; training would not match inference"
        )
    if len(full_ids) == len(prompt_ids):
        raise ValueError(f"{row['id']}: the answer adds no tokens")
    n_prompt = len(prompt_ids)
    return Example(full_ids, [0] * n_prompt + [1] * (len(full_ids) - n_prompt))


@dataclass(frozen=True)
class Encoded:
    examples: list[Example]
    too_long: list[str]  # ids left out, longer than max_seq_length


def encode_all(
    tokenizer: ChatTokenizer,
    rows: Sequence[Mapping[str, Any]],
    template_kwargs: Mapping[str, Any],
    max_seq_length: int,
) -> Encoded:
    """Encode every row; rows longer than max_seq_length are left out, never cut (a cut answer
    would teach the student to stop mid-JSON)."""
    examples, too_long = [], []
    for row in rows:
        ex = encode(tokenizer, row, template_kwargs)
        if len(ex.input_ids) > max_seq_length:
            too_long.append(str(row["id"]))
        else:
            examples.append(ex)
    return Encoded(examples, too_long)


def token_stats(examples: Sequence[Example]) -> dict[str, int]:
    lengths = sorted(len(e.input_ids) for e in examples)
    if not lengths:
        return {"sequences": 0}
    return {
        "sequences": len(lengths),
        "tokens": sum(lengths),
        "answer_tokens": sum(e.answer_tokens for e in examples),
        "max_length": lengths[-1],
        "p50_length": lengths[len(lengths) // 2],
        "p99_length": lengths[min(len(lengths) - 1, round(0.99 * (len(lengths) - 1)))],
    }


# ---------------------------------------------------------------- guards and records


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def check_leakage_manifest(manifest_path: Path, train_path: Path) -> str:
    """Refuse to train unless the leakage check passed on this very train file (golden rule 1).

    Returns the train file's sha256.
    """
    if not manifest_path.exists():
        raise ValueError(f"{manifest_path} is missing: run `make check-leakage` first")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if not manifest.get("passed"):
        raise ValueError(f"{manifest_path}: the leakage check failed")
    checked = manifest.get("checked_splits", {}).get("train", {}).get("sha256")
    sha = _sha256(train_path)
    if checked != sha:
        raise ValueError(
            f"{train_path} is not the train file the leakage check saw: run `make check-leakage`"
        )
    return sha


def git_commit() -> str | None:
    try:
        out = subprocess.run(
            ["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=True, timeout=10
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout.strip() or None


def _write_json(path: Path, data: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as fh:
        fh.write(json.dumps(data, ensure_ascii=False, indent=2) + "\n")


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    with path.open(encoding="utf-8") as fh:
        return [json.loads(line) for line in fh if line.strip()]


def batch_shape_problems(
    effective: Mapping[str, Any], documents: int, cfg: TrainConfig
) -> list[str]:
    """Where the trainer's batch shape differs from the config (empty: none).

    Unsloth may pack documents and change gradient accumulation on its own; with packing off
    in the config, every document must be its own row and the batch shape as configured.
    """
    problems = []
    if effective["train_rows"] != documents:
        problems.append(f"{effective['train_rows']} train rows for {documents} documents")
    if effective["packing"]:
        problems.append("packing is on")
    for key, want in (
        ("per_device_batch_size", cfg.per_device_batch_size),
        ("gradient_accumulation_steps", cfg.gradient_accumulation_steps),
    ):
        if effective[key] != want:
            problems.append(f"{key} is {effective[key]}, not {want}")
    return problems


# ---------------------------------------------------------------- training (GPU)


def _fit(  # pragma: no cover - needs a CUDA GPU and the train dependency group
    cfg: TrainConfig, rows: list[Mapping[str, Any]], run_dir: Path, resume: bool = False
) -> dict[str, Any]:
    """Load the base model, train LoRA adapters, save the adapter and the merged model."""
    if cfg.packing is False:
        os.environ["UNSLOTH_DEFAULT_PACKING"] = "0"  # read when the trainer is built
    import torch
    import unsloth  # must be imported before transformers / trl
    from datasets import Dataset
    from trl import SFTConfig, SFTTrainer
    from unsloth import FastLanguageModel, FastModel

    loader = FastLanguageModel if cfg.loader == "language" else FastModel
    model, processor = loader.from_pretrained(
        cfg.base_model,
        max_seq_length=cfg.max_seq_length,
        load_in_4bit=cfg.load_in_4bit,
        load_in_16bit=not cfg.load_in_4bit,
        full_finetuning=False,
        random_state=cfg.seed,
    )
    tokenizer = getattr(processor, "tokenizer", processor)  # multimodal models wrap it
    model = loader.get_peft_model(
        model,
        r=cfg.lora.r,
        lora_alpha=cfg.lora.alpha,
        lora_dropout=cfg.lora.dropout,
        target_modules=cfg.lora.target_modules,
        bias="none",
        use_gradient_checkpointing="unsloth",
        random_state=cfg.seed,
    )
    encoded = encode_all(tokenizer, rows, cfg.chat_template_kwargs, cfg.max_seq_length)
    stats = token_stats(encoded.examples)
    typer.echo(f"{stats} ({len(encoded.too_long)} rows over {cfg.max_seq_length} tokens left out)")
    dataset = Dataset.from_list(
        [{"input_ids": e.input_ids, "completion_mask": e.completion_mask} for e in encoded.examples]
    )
    args = SFTConfig(
        output_dir=str(run_dir / "checkpoints"),
        per_device_train_batch_size=cfg.per_device_batch_size,
        gradient_accumulation_steps=cfg.gradient_accumulation_steps,
        num_train_epochs=cfg.epochs,
        learning_rate=cfg.learning_rate,
        lr_scheduler_type=cfg.lr_scheduler,
        warmup_ratio=cfg.warmup_ratio,
        optim="adamw_8bit",
        bf16=True,
        logging_steps=5,
        save_strategy="steps" if cfg.checkpoint_steps else "no",
        save_steps=cfg.checkpoint_steps or 500,
        save_total_limit=1,
        max_length=cfg.max_seq_length,
        completion_only_loss=True,
        seed=cfg.seed,
        data_seed=cfg.seed,
        report_to="none",
        dataset_num_proc=1,
        **({} if cfg.packing is None else {"packing": cfg.packing}),
    )
    trainer = SFTTrainer(model=model, processing_class=tokenizer, train_dataset=dataset, args=args)
    effective = {
        "train_rows": len(trainer.train_dataset),
        "per_device_batch_size": trainer.args.per_device_train_batch_size,
        "gradient_accumulation_steps": trainer.args.gradient_accumulation_steps,
        "packing": bool(getattr(trainer.args, "packing", False)),
        "padding_free": bool(getattr(trainer.args, "padding_free", False)),
    }
    typer.echo(f"Effective batch shape: {effective}")
    if cfg.packing is False:
        problems = batch_shape_problems(effective, len(dataset), cfg)
        if problems:
            raise RuntimeError("the trainer changed the configured batch: " + "; ".join(problems))
    batch = next(iter(trainer.get_train_dataloader()))
    if not bool((batch["labels"] == -100).any()):
        raise RuntimeError("no prompt token is masked: the loss would include the prompt")
    torch.cuda.reset_peak_memory_stats()
    start = time.perf_counter()
    trainer.train(resume_from_checkpoint=True if resume else None)
    runtime = time.perf_counter() - start
    model.save_pretrained(str(run_dir / "adapter"))
    tokenizer.save_pretrained(str(run_dir / "adapter"))
    merged = cfg.artifacts_dir.expanduser() / run_dir.name / "merged"
    model.save_pretrained_merged(str(merged), processor, save_method="merged_16bit")

    import peft
    import transformers
    import trl

    return {
        "data": {"rows": len(rows), "too_long": encoded.too_long, **stats},
        "steps": trainer.state.global_step,
        "effective_batch": {
            **effective,
            "documents_per_step": round(
                len(dataset) * cfg.epochs / max(trainer.state.global_step, 1), 2
            ),
        },
        "resumed": resume,
        "runtime_s": round(runtime, 1),
        "peak_vram_gb": round(torch.cuda.max_memory_allocated() / 1e9, 2),
        "log_history": trainer.state.log_history,
        "merged_model": merged.as_posix(),
        "versions": {
            "torch": torch.__version__,
            "transformers": transformers.__version__,
            "trl": trl.__version__,
            "peft": peft.__version__,
            "unsloth": unsloth.__version__,
            "gpu": torch.cuda.get_device_name(0),
        },
    }


@app.command()
def train(
    config: Annotated[Path, typer.Option(help="Training config YAML (configs/train/).")],
    run_id: Annotated[str, typer.Option(help="Results go to results/<run_id>/.")],
    seed: Annotated[int | None, typer.Option(help="Override the config's seed.")] = None,
    results: Annotated[Path, typer.Option(help="Results root.")] = Path("results"),
    resume: Annotated[
        bool,
        typer.Option("--resume", help="Continue an interrupted run from its last checkpoint."),
    ] = False,
) -> None:
    """Fine-tune the student of a training config and save adapter, merged model and log."""
    cfg = load_config(config, TrainConfig)
    if seed is not None:
        cfg = cfg.model_copy(update={"seed": seed})
    train_sha = check_leakage_manifest(cfg.leakage_manifest, cfg.train_data)
    run_dir = results / run_id
    if (run_dir / "train_log.json").exists():
        raise typer.BadParameter(f"{run_dir} already holds a finished training run")
    resolved = cfg.model_dump(mode="json")
    config_path = run_dir / "train_config.yaml"
    if resume:
        if cfg.checkpoint_steps is None:
            raise typer.BadParameter("--resume needs checkpoint_steps in the config")
        if not config_path.exists() or (
            yaml.safe_load(config_path.read_text(encoding="utf-8")) != resolved
        ):
            raise typer.BadParameter("--resume needs the same config (and seed) as the run")
    data_seed = cfg.seed if cfg.data_seed is None else cfg.data_seed
    rows = select_rows(read_jsonl(cfg.train_data), cfg.train_size, cfg.include_noisy, data_seed)
    run_dir.mkdir(parents=True, exist_ok=True)
    with config_path.open("w", encoding="utf-8", newline="\n") as fh:
        yaml.safe_dump(resolved, fh, allow_unicode=True, sort_keys=False)
    typer.echo(
        f"Training {cfg.base_model} on {len(rows)} rows, seed {cfg.seed}, "
        f"{'QLoRA' if cfg.load_in_4bit else 'LoRA (16-bit base)'} -> {run_dir}"
    )
    log = _fit(cfg, rows, run_dir, resume)
    _write_json(
        run_dir / "train_log.json",
        {
            "config": config.as_posix(),
            "base_model": cfg.base_model,
            "seed": cfg.seed,
            "prompt_version": PROMPT_VERSION,
            "train_data": cfg.train_data.as_posix(),
            "train_sha256": train_sha,
            "git_commit": git_commit(),
            **log,
        },
    )
    typer.echo(f"Done in {log['runtime_s']:.0f}s; merged model in {log['merged_model']}")


def serve_config(student: Mapping[str, Any], run_id: str, cache_salt: str) -> dict[str, Any]:
    """The untuned student's serving config, renamed to the run: same request params, schema
    constraint and decoding; a different model name, so cached calls never mix. The cache salt
    names the exact GGUF and server flags: a re-export never reuses the old model's answers."""
    return {**student, "name": run_id, "model": run_id, "cache_salt": cache_salt}


@app.command("export-gguf")
def export_gguf(
    run_id: Annotated[str, typer.Option(help="Training run in results/<run_id>/.")],
    config: Annotated[
        Path | None, typer.Option(help="Training config (default: the run's train_config.yaml).")
    ] = None,
    seed: Annotated[int | None, typer.Option(help="Unused: conversion is deterministic.")] = None,
    results: Annotated[Path, typer.Option(help="Results root.")] = Path("results"),
) -> None:
    """Convert a run's merged model to GGUF and write its serving config (serve.yaml)."""
    del seed  # every CLI takes --seed (CLAUDE.md); nothing here is random
    run_dir = results / run_id
    cfg = load_config(config or run_dir / "train_config.yaml", TrainConfig)
    log = json.loads((run_dir / "train_log.json").read_text(encoding="utf-8"))
    merged = Path(log["merged_model"])
    gguf = merged.parent / f"{run_id}-{cfg.gguf_type.upper()}.gguf"
    src = cfg.llama_cpp_src.expanduser()
    command = [
        sys.executable,
        str(src / "convert_hf_to_gguf.py"),
        str(merged),
        "--outtype",
        cfg.gguf_type,
        "--outfile",
        str(gguf),
    ]
    env = {**os.environ, "PYTHONPATH": str(src / "gguf-py"), "NO_LOCAL_GGUF": ""}
    subprocess.run(command, check=True, env=env)
    gguf_sha = _sha256(gguf)
    salt = f"gguf={gguf_sha} server_args={' '.join(cfg.server_args)}"
    student = yaml.safe_load(cfg.student_config.read_text(encoding="utf-8"))
    with (run_dir / "serve.yaml").open("w", encoding="utf-8", newline="\n") as fh:
        fh.write(
            f"# Fine-tuned student {run_id}, served like {cfg.student_config.as_posix()}:\n"
            f"#   llama-server -m {gguf.as_posix()} --alias {run_id} --port 8080\n"
            "#                -ngl 99 -np 4 -c 32768 --jinja -fa on"
            + "".join(f" {arg}" for arg in cfg.server_args)
            + "\n"
        )
        yaml.safe_dump(serve_config(student, run_id, salt), fh, allow_unicode=True, sort_keys=False)
    _write_json(
        run_dir / "export.json",
        {"gguf": gguf.as_posix(), "sha256": gguf_sha, "server_args": cfg.server_args},
    )
    typer.echo(f"{gguf} and {run_dir / 'serve.yaml'}")


if __name__ == "__main__":  # pragma: no cover
    app()
