#!/usr/bin/env bash
# Run a command while the local llama-server serves a trained run's GGUF, with the server
# flags of configs/students/*.yaml. Usage: with_llama_server.sh results/<run_id> <command...>
# Optional overrides (benchmarks): LLAMA_GGUF (another GGUF), LLAMA_NGL (default 99),
# LLAMA_NP (parallel slots, default 4), LLAMA_CTX (total context, default 32768),
# LLAMA_ARGS (extra flags, space-separated, e.g. "-dev none -t 4").
set -euo pipefail
run_dir=$1
shift
run_id=$(basename "$run_dir")
gguf=${LLAMA_GGUF:-$(python -c "import json, sys; print(json.load(open(sys.argv[1]))['gguf'])" "$run_dir/export.json")}
# Extra flags of the run (TrainConfig.server_args), one per line.
mapfile -t extra < <(python -c "import json, sys; print(*json.load(open(sys.argv[1])).get('server_args', []), sep='\\n')" "$run_dir/export.json" | tr -d '\r' | sed '/^$/d')
server=${LLAMA_SERVER:-$HOME/llm/llama.cpp/llama-server}
log="${TMPDIR:-/tmp}/llama-server-$run_id.log"
read -r -a bench_args <<<"${LLAMA_ARGS:-}"
"$server" -m "$gguf" --alias "$run_id" --port 8080 -ngl "${LLAMA_NGL:-99}" -np "${LLAMA_NP:-4}" \
  -c "${LLAMA_CTX:-32768}" --jinja -fa on "${extra[@]}" "${bench_args[@]}" \
  >"$log" 2>&1 &
pid=$!
trap 'kill "$pid" 2>/dev/null; wait "$pid" 2>/dev/null || true' EXIT
for _ in $(seq 120); do
  curl -sf http://127.0.0.1:8080/health >/dev/null && break
  kill -0 "$pid" 2>/dev/null || { echo "llama-server exited, see $log" >&2; exit 1; }
  sleep 2
done
curl -sf http://127.0.0.1:8080/health >/dev/null || { echo "llama-server not ready, see $log" >&2; exit 1; }
"$@" </dev/null
