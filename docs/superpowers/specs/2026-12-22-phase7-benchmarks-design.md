# Phase 7: serving benchmarks and cost (design, approved 2026-12-22)

## Intent
SPEC §1 claims more than accuracy: the student costs under 5% of the teacher per 1,000 invoices,
has lower latency, and runs on a laptop CPU. None of this was measured yet (`make bench` was a
stub). This phase measures it with numbers that can be rerun by one command.

## Decisions (approved by the user)
- **Model:** the v2 student (`qwen3.5-2b_v2_s<seed>`), the one the 2026-12-19 verdict favours.
  Latency runs use seed 20261215; the accuracy ablations use all three seeds (mean ± std).
- **llama.cpp on the GPU instead of vLLM:** vLLM does not install on Windows (decisions,
  2026-12-08). llama-server (CUDA, flash attention, the server flags of the trained runs) serves
  the Q8_0 GGUF; concurrency 1, 8, 32 (`-np 32`, 4,096 context tokens per slot; the longest set-2
  request needs ~3,000).
- **CPU = this desktop, not a laptop:** Intel i7-7700 (4 cores / 8 threads, 2017), 32 GB RAM,
  llama.cpp with `-dev none -ngl 0` so no GPU op offload. Reported as a stand-in: current laptop
  CPUs are usually faster than this one. Q8_0 and Q4_K_M, concurrency 1.
- **Benchmark inputs:** set 2 (`test_external2`, the realistic external set). GPU runs use all 195
  items at each concurrency; the CPU and teacher runs use the same 50 items, a fixed seeded
  subset, and the GPU numbers are also reported on that subset so the three compare item for item.
  Warm-up requests (not counted) precede every timed run. Every call bypasses the disk cache.
- **Accuracy impact:** Q4_K_M (quantized from each run's merged 16-bit model) and decoding without
  the JSON-schema constraint, each vs the shipped Q8_0 + constrained decoding, on `test_external2`
  and `test_handmade`, paired bootstrap (`make compare`). Reporting only; no choice is made on it.
- **Teacher latency:** 50 uncached calls to gpt-oss-120b on Groq at concurrency 1 (~$0.08, the
  user approved). Teacher cost per 1,000 invoices: the logged token counts of its set-2 run ×
  the Groq list price recorded on 2026-12-12 ($0.33 / $0.71 per million input / output tokens).
- **Student cost per 1,000 invoices:** an assumed rental price for the same GPU class (RTX 3060)
  ÷ the measured throughput at the best concurrency; price, source and date recorded. Also the
  measured GPU board energy (nvidia-smi power samples during the run) and the CPU energy bounded
  by its 65 W TDP, as Wh per 1,000 invoices.

## Criteria (fixed before running)
- **Cost:** student cost per 1,000 < 5% of the teacher's.
- **Latency:** student GPU p50 and p95 at concurrency 1 below the teacher's on the same 50 items.
- **Runs on CPU:** the CPU run completes all 50 items; its field accuracy on those 50 is reported
  next to the GPU run's, and its p50 / p95 latency are stated with the hardware.

## Left to the builder
Script layout (`scripts/benchmark_latency.py`, `configs/bench.yaml`, `results/bench/`), percentile
method (linear interpolation, tested by hand), how server flags are passed to
`scripts/with_llama_server.sh` (environment overrides with the current defaults).
