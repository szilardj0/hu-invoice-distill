#!/usr/bin/env bash
# Comparisons and summaries for the tax-number repair (run after `make taxfix-all`):
# every repaired run vs its source on the three test sets, the repaired students vs the repaired
# teacher on set 2, the v2 runs on val, then results/taxfix_val/ and results/taxfix/ summaries.
# See docs/superpowers/specs/2026-12-23-taxfix-design.md.
set -euo pipefail
cd "$(dirname "$0")/.."
TEACHER=teacher_gptoss120b_v2
V2="qwen3.5-2b_v2_s20261215 qwen3.5-2b_v2_s20261216 qwen3.5-2b_v2_s20261217"
V1="qwen3.5-2b_s20261215_datefmt qwen3.5-2b_s20261216_datefmt qwen3.5-2b_s20261217_datefmt"
compare() { uv run python -m hu_invoice.infer compare --baseline "$1" --candidate "$2" --set "$3" >/dev/null; }

for run in $TEACHER $V2 $V1; do
  for set in test test_handmade test_external2; do compare "$run" "${run}_taxfix" "$set"; done
done
v2_args=()
for run in $V2; do
  compare "${TEACHER}_taxfix" "${run}_taxfix" test_external2
  for set in val val_v2; do compare "$run" "${run}_taxfix" "$set"; done
  v2_args+=(--run "$run")
done
uv run python scripts/taxfix_report.py "${v2_args[@]}" --set val --set val_v2 \
  --out-dir results/taxfix_val --gold-check data/val/val.jsonl >/dev/null
uv run python scripts/taxfix_report.py --gold-check data/val/val.jsonl
