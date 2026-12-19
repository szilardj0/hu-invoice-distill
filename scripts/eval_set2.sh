#!/usr/bin/env bash
# Reproduces the whole v2-vs-v1 evaluation on external set 2 (docs/superpowers/specs/
# 2026-12-16-v2-training-data-design.md, section 4). Needs the GPU, the trained runs under results/
# and the teacher's predictions (results/teacher_gptoss120b_v2/, not rerun here: it costs money).
# Predictions are sequential (one llama-server on port 8080). Usage: make eval-set2
#
# - v1 arms (qwen3.5-2b_s<seed>_datefmt): their directories hold only serve.yaml (date_format on)
#   and outputs, so the GGUF of results/qwen3.5-2b_s<seed> is served (SERVE_RUN).
# - v2 val sanity: outputs are keyed by the data file's stem (metrics_<stem>.json), and the v1 val
#   and the v2 val rows are both called val.jsonl, so the v2 val is run from a copy named
#   val_v2.jsonl (a copy of data/v2/val/val.jsonl) to keep both results.
set -euo pipefail
cd "$(dirname "$0")/.."
SEEDS=(20261215 20261216 20261217)
TEACHER=teacher_gptoss120b_v2
E2=data/external2/test_external2.jsonl
V1=qwen3.5-2b_s
V2=qwen3.5-2b_v2_s

predict() {  # run-id, set path, [serve run]
  make predict-set RUN_ID="$1" SET_PATH="$2" ${3:+SERVE_RUN="$3"}
}

# 1. v1 date-format arms and v2 runs on set 2
for s in "${SEEDS[@]}"; do
  predict "${V1}${s}_datefmt" "$E2" "${V1}${s}"
  predict "${V2}${s}" "$E2"
done

# 2. v2 on the synthetic test (regression check) and the hand-made set (post hoc)
for s in "${SEEDS[@]}"; do
  predict "${V2}${s}" data/test/test.jsonl
  predict "${V2}${s}" data/handmade/test_handmade.jsonl
done

# 3. v2 val sanity (not used for choices): v1 val rows, then the v2 val rows
[ -f data/v2/val/val_v2.jsonl ] || cp data/v2/val/val.jsonl data/v2/val/val_v2.jsonl
for s in "${SEEDS[@]}"; do
  predict "${V2}${s}" data/v2/val/val_v2.jsonl
  predict "${V2}${s}" data/val/val.jsonl
done

# 4. paired comparisons (CPU): v2 vs its v1 seed on three sets; each arm vs the teacher on set 2
for s in "${SEEDS[@]}"; do
  for set in test_external2 test test_handmade; do
    make compare BASE="${V1}${s}_datefmt" CAND="${V2}${s}" SET="$set"
  done
  make compare BASE="$TEACHER" CAND="${V1}${s}_datefmt" SET=test_external2
  make compare BASE="$TEACHER" CAND="${V2}${s}" SET=test_external2
done

# 5. error analysis (CPU) of the six students and the teacher on set 2, then the verdict
for run in "${V1}"{20261215,20261216,20261217}_datefmt "${V2}"{20261215,20261216,20261217} "$TEACHER"; do
  make error-analysis RUN="$run" SET=test_external2
done
make verdict-v2
