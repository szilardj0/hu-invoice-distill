# CLAUDE.md

## Project: `hu-invoice-distill`

Distill a large "teacher" LLM into a small (1–3B) open-weight "student" model that extracts structured JSON from **Hungarian invoices**, and prove with honest benchmarks that the student matches the teacher closely at a fraction of the cost and latency.

This is a **portfolio project** for AI/ML engineering job applications. Reviewers will judge it on: rigorous evaluation, clean reproducible code, honest results, and a clear write-up. Optimize for those, not for feature count.

The full design lives in `docs/SPEC.md`. Read it before starting any new phase.

## Golden rules (never break these)

1. **No test-set leakage.** Anything in `data/test/` must never be used for training, prompt few-shot examples, or hyperparameter tuning. Use `data/val/` for tuning. Run `make check-leakage` before every training run.
2. **No real personal or tax data.** All companies, people, addresses, tax numbers and bank accounts are synthetic. Never commit real invoices. Generated tax numbers must be format-valid but are random.
3. **Results must be reproducible.** Every run sets seeds, logs its config, and writes results to `results/<run_id>/`. Never hand-edit numbers in the README. Generate tables from result files with `scripts/make_report.py`.
4. **Report honestly.** If the student loses, say so and explain why. Never cherry-pick runs. Report mean ± std over at least 3 seeds for final numbers.
5. **Don't change the schema silently.** `src/hu_invoice/schema.py` is the single source of truth. Changing it invalidates generated data and results, so ask the user first.
6. **Ask before spending money.** Teacher API calls and GPU rentals cost money. Before any run that makes more than 100 API calls, print an estimated cost and wait for confirmation.

## Tech stack

- Python 3.11+, dependencies managed with **uv** (`pyproject.toml`, `uv.lock`)
- **Pydantic v2** for the schema and validation
- **Hugging Face** `transformers`, `datasets`, `peft`, **TRL**, and **Unsloth** for QLoRA fine-tuning
- **vLLM** for GPU serving with JSON-schema-constrained decoding; **llama.cpp** (GGUF) for CPU/laptop inference
- **FastAPI** for the API, **Gradio** for the Hugging Face Space demo
- Teacher access via a thin provider-agnostic client in `src/hu_invoice/teacher.py` (works with an OpenAI-compatible endpoint, so the teacher can be a large open-weight model or a commercial API)
- Experiment tracking: Weights & Biases (optional; fall back to local JSON logs)
- Quality: `ruff` (lint + format), `mypy` (strict on `src/`), `pytest`

Model names, API endpoints and hyperparameters live in `configs/*.yaml`, never hard-coded.

## Repository layout

```
hu-invoice-distill/
├── CLAUDE.md
├── README.md                # results-first write-up (generated tables)
├── Makefile
├── pyproject.toml
├── configs/                 # YAML: generation, training, eval, serving
├── docs/
│   ├── SPEC.md              # full design spec
│   └── decisions.md         # short log of design decisions and why
├── data/                    # git-ignored except small samples + manifests
│   ├── raw_records/         # generated ground-truth JSON records
│   ├── train/ val/ test/    # (input_text, target_json) pairs as JSONL
│   └── samples/             # 10 committed examples for the README
├── src/hu_invoice/
│   ├── schema.py            # Pydantic models (source of truth)
│   ├── validators.py        # tax number / IBAN / arithmetic checks
│   ├── normalize.py         # HU number, date, currency parsing
│   ├── generator/
│   │   ├── records.py       # random consistent invoice records
│   │   ├── render.py        # templates → invoice text (layouts, styles)
│   │   ├── noise.py         # OCR-style corruption
│   │   └── teacher_render.py# teacher-written free-form invoices
│   ├── teacher.py           # teacher client + caching + cost tracking
│   ├── prompts.py           # extraction prompt (shared by all models)
│   ├── train.py             # QLoRA fine-tuning entry point
│   ├── infer.py             # batch inference for any model backend
│   ├── evaluate.py          # metrics
│   └── serve/               # FastAPI app, vLLM + llama.cpp backends
├── scripts/                 # one-off CLI scripts (make_report, export_gguf, benchmark_latency)
├── results/                 # per-run metrics, predictions, configs
├── demo/                    # Gradio app for HF Spaces
└── tests/
```

## Common commands

```bash
make setup            # uv sync, pre-commit install
make lint             # ruff check + ruff format --check + mypy
make test             # pytest
make gen-records N=10000
make gen-data         # render records → train/val/test JSONL
make check-leakage    # near-duplicate check between splits
make baseline MODEL=<config>   # zero-/few-shot eval of a model
make train CONFIG=configs/train/qlora_base.yaml
make eval RUN=<run_id>
make bench            # latency/throughput/cost benchmarks
make report           # regenerate README tables + charts from results/
```

Keep the Makefile targets working. If you add a pipeline step, add a target.

## Coding conventions

- Type hints everywhere; `mypy --strict` must pass on `src/`.
- Small pure functions; I/O only at the edges (CLI scripts, `infer.py`, `teacher.py`).
- CLIs use `typer`. Every CLI accepts `--config` and `--seed`.
- All data files are JSONL with one object per line, UTF-8, `ensure_ascii=False` (keep Hungarian accents readable).
- Money is stored as `Decimal` in Python and as a number (not a string) in JSON output; never use float for money comparisons.
- Dates are ISO `YYYY-MM-DD` in the schema output.
- Cache every teacher call on disk (keyed by a hash of model + prompt + params) so reruns are free.
- Write tests for: schema validation, every validator, number/date normalization, the metrics, and the leakage checker. Metrics bugs invalidate the whole project, so test them with hand-computed cases.
- Commit in small logical steps with descriptive messages.

## How to work on this project

- Work phase by phase as listed in `docs/SPEC.md` § Milestones. Don't start a phase before the previous one's "done when" criteria are met.
- At the start of a session, read `docs/decisions.md` and the latest `results/` to see where things stand.
- When you make a non-obvious design choice, add a 2–3 line entry to `docs/decisions.md`.
- Prefer the simplest thing that gives a trustworthy number. Don't add infrastructure (databases, queues, k8s) this project doesn't need.
- If a GPU is required and none is available locally, stop and tell the user. Don't silently fall back to CPU training.
- When results look surprisingly good, suspect leakage or a metric bug first and verify before reporting.
