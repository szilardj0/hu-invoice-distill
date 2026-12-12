# hu-invoice-distill — pipeline entry points. See CLAUDE.md for the command list.
# Targets for phases not built yet fail loudly instead of silently doing nothing.

.DEFAULT_GOAL := help
UV ?= uv
RUN := $(UV) run

N ?= 10000
N_RENDERS ?= 2000
MODEL ?=
CONFIG ?= configs/train/qlora_base.yaml
RUN_ID ?=
SHOTS ?= 0

define not_implemented
	@echo "make $@: not implemented yet ($(1)). See docs/SPEC.md § Milestones." >&2
	@exit 1
endef

.PHONY: help setup lint format test gen-records render-samples teacher-render handmade-cards tessdata handmade-fill handmade-sample handmade-extract handmade-review handmade-build gen-data check-leakage baseline baseline-val train eval bench report

help:  ## List targets
	@grep -E '^[a-z-]+:.*## ' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  %-15s %s\n", $$1, $$2}'

setup:  ## Install dependencies and git hooks
	$(UV) sync
	$(RUN) pre-commit install

lint:  ## ruff check + ruff format --check + mypy --strict
	$(RUN) ruff check .
	$(RUN) ruff format --check .
	$(RUN) mypy

format:  ## Auto-fix lint issues and format code
	$(RUN) ruff check --fix .
	$(RUN) ruff format .

test:  ## Run the test suite
	$(RUN) pytest --cov

gen-records:  ## Generate N ground-truth invoice records (N=10000)
	$(RUN) python -m hu_invoice.generator.cli gen-records --config configs/generation.yaml -n $(N)

render-samples:  ## Render 20 varied template samples to data/samples/ for review
	$(RUN) python -m hu_invoice.generator.cli render-samples --config configs/generation.yaml

teacher-render:  ## Free-form renders by the local render teacher (Qwen3.6 on llama-server :8080)
	$(RUN) python -m hu_invoice.generator.cli teacher-render --config configs/teacher/render_local.yaml -n $(N_RENDERS)

handmade-cards:  ## Printable data cards for the hand-made test set (data/handmade/)
	$(RUN) python -m hu_invoice.handmade.cli cards --config configs/handmade.yaml

tessdata:  ## Fetch Hungarian OCR data (tessdata_fast, Apache-2.0) into .cache/tessdata, verified
	mkdir -p .cache/tessdata
	curl -sSL -o .cache/tessdata/hun.traineddata https://raw.githubusercontent.com/tesseract-ocr/tessdata_fast/main/hun.traineddata
	test "$$(git hash-object .cache/tessdata/hun.traineddata)" = 5d24fa8e922d6b57853dcb0cc490060c76643cab

handmade-fill:  ## Fill cards into templates_external/, export PDFs (Edge/Word/Excel), OCR a share
	$(RUN) python -m hu_invoice.handmade.cli fill --config configs/handmade.yaml

handmade-sample:  ## Pick the random spot-check sample of auto-filled invoices
	$(RUN) python -m hu_invoice.handmade.cli sample --config configs/handmade.yaml

handmade-extract:  ## Extract text from data/handmade/exports/ (PDF or TXT)
	$(RUN) python -m hu_invoice.handmade.cli extract

handmade-review:  ## Open the local review/labeling page (http://127.0.0.1:8765)
	$(RUN) python -m hu_invoice.handmade.cli review

handmade-build:  ## Write data/handmade/test_handmade.jsonl from finished items
	$(RUN) python -m hu_invoice.handmade.cli build

gen-data:  ## Split records into train/val/test JSONL (template + teacher renders, noise)
	$(RUN) python -m hu_invoice.generator.cli gen-data --config configs/data.yaml

check-leakage:  ## Fail if a test item shares a record/label with train+val or is a near duplicate
	$(RUN) python -m hu_invoice.generator.cli check-leakage --config configs/data.yaml

baseline:  ## Zero-/few-shot eval on both test sets (MODEL=<config> RUN_ID=<id> [SHOTS=0])
	$(RUN) python -m hu_invoice.infer predict --model-config $(MODEL) --run-id $(RUN_ID) --shots $(SHOTS) --data data/test/test.jsonl
	$(RUN) python -m hu_invoice.infer predict --model-config $(MODEL) --run-id $(RUN_ID) --shots $(SHOTS) --data data/handmade/test_handmade.jsonl
	$(RUN) python -m hu_invoice.infer score --run-id $(RUN_ID)

baseline-val:  ## Zero-/few-shot eval on val, for choices (MODEL=<config> RUN_ID=<id> [SHOTS=0])
	$(RUN) python -m hu_invoice.infer predict --model-config $(MODEL) --run-id $(RUN_ID) --shots $(SHOTS) --data data/val/val.jsonl
	$(RUN) python -m hu_invoice.infer score --run-id $(RUN_ID)

train:  ## QLoRA fine-tuning (CONFIG=<yaml>)
	$(call not_implemented,Phase 6)

eval:  ## Score a run (RUN=<run_id>)
	$(RUN) python -m hu_invoice.infer score --run-id $(RUN)

bench:  ## Latency / throughput / cost benchmarks
	$(call not_implemented,Phase 7)

report:  ## Regenerate README tables and charts from results/
	$(call not_implemented,Phase 9)
