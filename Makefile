# hu-invoice-distill — pipeline entry points. See CLAUDE.md for the command list.
# Targets for phases not built yet fail loudly instead of silently doing nothing.

.DEFAULT_GOAL := help
UV ?= uv
UVRUN := $(UV) run

N ?= 10000
N_RENDERS ?= 2000
MODEL ?=
CONFIG ?= configs/train/qlora_base.yaml
RUN_ID ?=
SHOTS ?= 0
# DATA is a data CONFIG (check-leakage only); JSONL paths are SET_PATH (predict-set) and VAL.
DATA ?= configs/data.yaml
SET_PATH ?=
SERVE_RUN ?=
VAL ?= data/val/val.jsonl
HM_CONFIG ?= configs/handmade.yaml
HM_ROOT ?= data/handmade

define not_implemented
	@echo "make $@: not implemented yet ($(1)). See docs/SPEC.md § Milestones." >&2
	@exit 1
endef

.PHONY: help setup lint format test gen-records render-samples teacher-render handmade-cards tessdata handmade-fill handmade-sample handmade-extract handmade-review handmade-build gen-data gen-data-v2 check-leakage predict-set verdict-v2 eval-set2 baseline baseline-val train finetuned-val finetuned-test eval compare error-analysis postal-county taxfix taxfix-all taxfix-report bench-variants bench report

help:  ## List targets
	@grep -E '^[a-z0-9-]+:.*## ' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  %-15s %s\n", $$1, $$2}'

setup:  ## Install dependencies and git hooks
	$(UV) sync
	$(UVRUN) pre-commit install

lint:  ## ruff check + ruff format --check + mypy --strict
	$(UVRUN) ruff check .
	$(UVRUN) ruff format --check .
	$(UVRUN) mypy

format:  ## Auto-fix lint issues and format code
	$(UVRUN) ruff check --fix .
	$(UVRUN) ruff format .

test:  ## Run the test suite
	$(UVRUN) pytest --cov

gen-records:  ## Generate N ground-truth invoice records (N=10000)
	$(UVRUN) python -m hu_invoice.generator.cli gen-records --config configs/generation.yaml -n $(N)

render-samples:  ## Render 20 varied template samples to data/samples/ for review
	$(UVRUN) python -m hu_invoice.generator.cli render-samples --config configs/generation.yaml

teacher-render:  ## Free-form renders by the local render teacher (Qwen3.6 on llama-server :8080)
	$(UVRUN) python -m hu_invoice.generator.cli teacher-render --config configs/teacher/render_local.yaml -n $(N_RENDERS)

handmade-cards:  ## Printable data cards for the hand-made test set (data/handmade/)
	$(UVRUN) python -m hu_invoice.handmade.cli cards --config $(HM_CONFIG) --root $(HM_ROOT)

tessdata:  ## Fetch Hungarian OCR data (tessdata_fast, Apache-2.0) into .cache/tessdata, verified
	mkdir -p .cache/tessdata
	curl -sSL -o .cache/tessdata/hun.traineddata https://raw.githubusercontent.com/tesseract-ocr/tessdata_fast/main/hun.traineddata
	test "$$(git hash-object .cache/tessdata/hun.traineddata)" = 5d24fa8e922d6b57853dcb0cc490060c76643cab

handmade-fill:  ## Fill cards into templates_external/, export PDFs (Edge/Word/Excel), OCR a share
	$(UVRUN) python -m hu_invoice.handmade.cli fill --config $(HM_CONFIG) --root $(HM_ROOT)

handmade-sample:  ## Pick the random spot-check sample of auto-filled invoices
	$(UVRUN) python -m hu_invoice.handmade.cli sample --config $(HM_CONFIG) --root $(HM_ROOT)

handmade-extract:  ## Extract text from data/handmade/exports/ (PDF or TXT)
	$(UVRUN) python -m hu_invoice.handmade.cli extract --root $(HM_ROOT)

handmade-review:  ## Open the local review/labeling page (http://127.0.0.1:8765)
	$(UVRUN) python -m hu_invoice.handmade.cli review --root $(HM_ROOT)

handmade-build:  ## Write data/handmade/test_handmade.jsonl from finished items
	$(UVRUN) python -m hu_invoice.handmade.cli build --config $(HM_CONFIG) --root $(HM_ROOT)

gen-data:  ## Split records into train/val/test JSONL (template + teacher renders, noise)
	$(UVRUN) python -m hu_invoice.generator.cli gen-data --config configs/data.yaml

gen-data-v2:  ## v2 splits into data/v2/: letterhead templates + real-OCR share (~1 h of OCR)
	$(UVRUN) python -m hu_invoice.generator.cli gen-data --config configs/data_v2.yaml

check-leakage:  ## Fail if a test item shares a record/label with train+val or is a near duplicate (DATA=<config>)
	$(UVRUN) python -m hu_invoice.generator.cli check-leakage --config $(DATA)

baseline:  ## Zero-/few-shot eval on both test sets (MODEL=<config> RUN_ID=<id> [SHOTS=0])
	$(UVRUN) python -m hu_invoice.infer predict --model-config $(MODEL) --run-id $(RUN_ID) --shots $(SHOTS) --data data/test/test.jsonl
	$(UVRUN) python -m hu_invoice.infer predict --model-config $(MODEL) --run-id $(RUN_ID) --shots $(SHOTS) --data data/handmade/test_handmade.jsonl
	$(UVRUN) python -m hu_invoice.infer score --run-id $(RUN_ID)

baseline-val:  ## Zero-/few-shot eval on val, for choices (MODEL=<config> RUN_ID=<id> [SHOTS=0])
	$(UVRUN) python -m hu_invoice.infer predict --model-config $(MODEL) --run-id $(RUN_ID) --shots $(SHOTS) --data data/val/val.jsonl
	$(UVRUN) python -m hu_invoice.infer score --run-id $(RUN_ID)

train: check-leakage  ## Fine-tune a student, then export GGUF (CONFIG=<yaml> RUN_ID=<id> [SEED=] [RESUME=1])
	$(UVRUN) --group train python -m hu_invoice.train train --config $(CONFIG) --run-id $(RUN_ID) $(if $(SEED),--seed $(SEED)) $(if $(RESUME),--resume)
	$(UVRUN) --group train python -m hu_invoice.train export-gguf --run-id $(RUN_ID)

finetuned-val:  ## Serve a trained run on llama-server and score it on val (RUN_ID=<id> [VAL=<jsonl>])
	bash scripts/with_llama_server.sh results/$(RUN_ID) \
	  $(UVRUN) python -m hu_invoice.infer predict --model-config results/$(RUN_ID)/serve.yaml --run-id $(RUN_ID) --data $(VAL) --yes
	$(UVRUN) python -m hu_invoice.infer score --run-id $(RUN_ID)

finetuned-test:  ## Final eval of a trained run on both test sets (RUN_ID=<id>); never for choices
	bash scripts/with_llama_server.sh results/$(RUN_ID) \
	  $(UVRUN) python -m hu_invoice.infer predict --model-config results/$(RUN_ID)/serve.yaml --run-id $(RUN_ID) --data data/test/test.jsonl --yes
	bash scripts/with_llama_server.sh results/$(RUN_ID) \
	  $(UVRUN) python -m hu_invoice.infer predict --model-config results/$(RUN_ID)/serve.yaml --run-id $(RUN_ID) --data data/handmade/test_handmade.jsonl --yes
	$(UVRUN) python -m hu_invoice.infer score --run-id $(RUN_ID)

predict-set:  ## Serve a GGUF, predict one set, score (RUN_ID=<id> SET_PATH=<jsonl> [SERVE_RUN=<run whose GGUF to serve, default RUN_ID>])
	@test -n "$(RUN_ID)" -a -n "$(SET_PATH)" || { echo "predict-set needs RUN_ID=<id> SET_PATH=<jsonl>" >&2; exit 2; }
	bash scripts/with_llama_server.sh results/$(or $(SERVE_RUN),$(RUN_ID)) \
	  $(UVRUN) python -m hu_invoice.infer predict --model-config results/$(RUN_ID)/serve.yaml --run-id $(RUN_ID) --data $(SET_PATH) --yes
	$(UVRUN) python -m hu_invoice.infer score --run-id $(RUN_ID)

eval-set2:  ## Whole v2 evaluation on external set 2: predictions, compares, error analysis, verdict (GPU, ~hours)
	bash scripts/eval_set2.sh

verdict-v2:  ## Pre-registered v2 verdicts -> results/verdicts/v2.json (reads existing results only)
	$(UVRUN) python scripts/v2_verdict.py

eval:  ## Score a run (RUN=<run_id>)
	$(UVRUN) python -m hu_invoice.infer score --run-id $(RUN)

compare:  ## Paired comparison with bootstrap intervals (BASE=<run> CAND=<run> SET=test|test_handmade|test_external2|val)
	$(UVRUN) python -m hu_invoice.infer compare --baseline $(BASE) --candidate $(CAND) --set $(SET)

error-analysis:  ## Categorize a run's failures (RUN=<run_id> [SET=test_handmade] [SAMPLE=50])
	$(UVRUN) python scripts/error_analysis.py --run $(RUN) --set $(or $(SET),test_handmade) $(if $(SAMPLE),--sample $(SAMPLE))

postal-county:  ## Postal code -> NAV county table from the Posta xlsx + Wikidata result in data/reference/ (tax-number repair)
	$(UVRUN) python scripts/build_postal_county.py

TAXFIX_RUNS := teacher_gptoss120b_v2 qwen3.5-2b_v2_s20261215 qwen3.5-2b_v2_s20261216 qwen3.5-2b_v2_s20261217 qwen3.5-2b_s20261215_datefmt qwen3.5-2b_s20261216_datefmt qwen3.5-2b_s20261217_datefmt

taxfix:  ## Tax-number repair of one run into results/<RUN_ID>_taxfix/, then score it (RUN_ID=<id> [SETS="test_external2 ..."])
	@test -n "$(RUN_ID)" || { echo "taxfix needs RUN_ID=<id>" >&2; exit 2; }
	$(UVRUN) python scripts/apply_taxfix.py --run-id $(RUN_ID) $(foreach s,$(SETS),--set $(s))
	$(UVRUN) python -m hu_invoice.infer score --run-id $(RUN_ID)_taxfix

taxfix-all:  ## Tax-number repair of the teacher and the six students (every set they have)
	for r in $(TAXFIX_RUNS); do $(MAKE) --no-print-directory taxfix RUN_ID=$$r || exit 1; done

taxfix-report:  ## Comparisons + results/taxfix{,_val}/summary.{json,md} for the repaired runs (after taxfix-all)
	bash scripts/taxfix_report.sh

bench-variants:  ## Q4_K_M and no-JSON-schema serving variants of the v2 runs (CPU, ~10 min)
	for s in 20261215 20261216 20261217; do \
	  $(UVRUN) python scripts/bench_variants.py q4km --run-id qwen3.5-2b_v2_s$$s && \
	  $(UVRUN) python scripts/bench_variants.py nojson --run-id qwen3.5-2b_v2_s$$s || exit 1; \
	done

bench:  ## Latency / throughput / CPU / cost benchmarks into results/bench/ ([STEPS="gpu cpu teacher accuracy summary"]; GPU + CPU, ~hours, ~$0.08 API)
	STEPS="$(or $(STEPS),gpu cpu teacher accuracy summary)" bash scripts/bench.sh

report:  ## Regenerate README tables and charts from results/
	$(call not_implemented,Phase 9)
