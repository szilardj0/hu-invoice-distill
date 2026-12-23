#!/usr/bin/env bash
# Phase 7 benchmarks end to end (SPEC §9; docs/superpowers/specs/2026-12-22-phase7-benchmarks-design.md).
#   1. GPU latency/throughput: the v2 student (Q8_0) at concurrency 1, 8, 32, one server start each
#   2. CPU latency: Q8_0 and Q4_K_M with no GPU at all (-dev none -ngl 0), concurrency 1, 50 items
#   3. Teacher latency: 50 uncached calls on the API, concurrency 1 (~$0.08)
#   4. Accuracy impact of Q4_K_M and of decoding without the JSON schema, 3 seeds, set 2 and set 1
#   5. results/bench/summary.json (cost per 1,000 invoices, criteria)
# Needs the variants first: scripts/bench_variants.py q4km / nojson --run-id <run> (make bench-variants).
# STEPS (default "gpu cpu teacher accuracy summary") picks steps.
set -euo pipefail
cd "$(dirname "$0")/.."
RUN=${RUN:-qwen3.5-2b_v2_s20261215}
SEEDS=${SEEDS:-"20261215 20261216 20261217"}
STEPS=${STEPS:-"gpu cpu teacher accuracy summary"}
BENCH="uv run python scripts/benchmark_latency.py run"
has() { [[ " $STEPS " == *" $1 "* ]]; }

if has gpu; then
  for c in 1 8 32; do
    LLAMA_NP=$c LLAMA_CTX=$((c * 4096)) bash scripts/with_llama_server.sh "results/$RUN" \
      $BENCH --model-config "results/$RUN/serve.yaml" --label "gpu_q8_c$c" --concurrency "$c" \
      --power --backend "llama.cpp CUDA, Q8_0, -ngl 99 -fa on -np $c -c $((c * 4096))"
  done
fi

if has cpu; then
  for variant in q8 q4km; do
    run_dir="results/$RUN"; [[ $variant == q4km ]] && run_dir="results/${RUN}_q4km"
    LLAMA_NGL=0 LLAMA_NP=1 LLAMA_CTX=4096 LLAMA_ARGS="-dev none -t 4" \
      bash scripts/with_llama_server.sh "$run_dir" \
      $BENCH --model-config "$run_dir/serve.yaml" --label "cpu_${variant}_c1" --subset-only \
      --backend "llama.cpp CPU only (-dev none -ngl 0 -t 4), $variant"
  done
fi

if has teacher; then
  $BENCH --model-config configs/teacher/extract_groq.yaml --label teacher_c1 --subset-only --yes \
    --backend "Groq API, gpt-oss-120b, reasoning_effort medium"
fi

if has accuracy; then
  for s in $SEEDS; do
    run=qwen3.5-2b_v2_s$s
    for set in data/external2/test_external2.jsonl data/handmade/test_handmade.jsonl; do
      make predict-set RUN_ID="${run}_q4km" SET_PATH="$set"
      make predict-set RUN_ID="${run}_nojson" SERVE_RUN="$run" SET_PATH="$set"
      name=$(basename "$set" .jsonl)
      make compare BASE="$run" CAND="${run}_q4km" SET="$name"
      make compare BASE="$run" CAND="${run}_nojson" SET="$name"
    done
  done
fi

if has summary; then
  uv run python scripts/benchmark_latency.py summary
fi
