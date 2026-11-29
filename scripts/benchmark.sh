#!/usr/bin/env bash
# Official benchmark driver.
#
#   ./scripts/benchmark.sh --ctx 4096  --backend stock
#   ./scripts/benchmark.sh --ctx 65536 --backend stock
#
# Context capacity is EXACTLY 4096 or 65536 as required by the methodology.
# The prompt is populated to (capacity - 128) and 128 tokens are generated, so
# the measured prompt is the populated context and every token of capacity is
# actually used and retained.
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1

CTX=4096
GEN=128
REPS=5
WARMUP=1
BACKEND=stock
NCMOE=3
SPEC=none
LABEL=""
EXTRA=()

MODEL_DEFAULT=/home/nomad/.lmstudio/models/JetBrains/Mellum2.1-12B-A2.5B-Thinking-GGUF/Mellum2.1-12B-A2.5B-Thinking-Q4_K_M.gguf
MODEL=${MODEL:-$MODEL_DEFAULT}
QUANT=${QUANT:-Q4_K_M}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --ctx) CTX="$2"; shift 2;;
    --gen) GEN="$2"; shift 2;;
    --reps) REPS="$2"; shift 2;;
    --warmup) WARMUP="$2"; shift 2;;
    --backend) BACKEND="$2"; shift 2;;
    --ncmoe) NCMOE="$2"; shift 2;;
    --spec) SPEC="$2"; shift 2;;
    --label) LABEL="$2"; shift 2;;
    --) shift; EXTRA=("$@"); break;;
    *) echo "unknown arg: $1" >&2; exit 2;;
  esac
done

ROOT=$(pwd)
case "$BACKEND" in
  stock)     BIN=$(cd "$ROOT/../llama-vulkan/llama-b12823" && pwd); BVER="b12823 (1.1.0-dev, 3ab385146)";;
  wackmall)  BIN=$HOME/apps/llama.cpp-wackmall/build/bin; BVER="wackmall fork (build 2026-11)";;
  *) echo "unknown backend: $BACKEND" >&2; exit 2;;
esac
[[ -d "$BIN" ]] || { echo "backend missing: $BIN" >&2; exit 1; }

BP_PORT=${BP_PORT:-8097}
TARGET=$(( CTX - GEN ))
TAG="ctx${CTX}-${BACKEND}${LABEL:+-$LABEL}-$(date +%Y%m%d-%H%M%S)"
mkdir -p results/raw results/summaries

export GGML_VK_ALLOW_GRAPHICS_QUEUE=1
export LD_LIBRARY_PATH="$BIN"
export MESA_VK_DEVICE_SELECT=${MESA_VK_DEVICE_SELECT:-1002:67df}

ARGS=(-m "$MODEL" -ngl 99 -c "$CTX" --device Vulkan0 --jinja --parallel 1
      -b 512 -ub 512 -t 6 -ncmoe "$NCMOE" -ctk f16 -ctv f16 --host 127.0.0.1 --port "$BP_PORT")

case "$SPEC" in
  none) ;;
  ngram-map-k4v)
    ARGS+=(--spec-type ngram-map-k4v --spec-ngram-map-k4v-size-n 8
           --spec-ngram-map-k4v-size-m 4 --spec-ngram-map-k4v-min-hits 1
           --spec-draft-n-max 64);;
  *) echo "unknown spec: $SPEC" >&2; exit 2;;
esac
ARGS+=("${EXTRA[@]}")

echo "backend : $BACKEND ($BVER)"
echo "model   : $MODEL"
echo "ctx     : $CTX capacity, $TARGET populated, $GEN generated"
echo "cmd     : $(basename "$BIN")/llama-server ${ARGS[*]}"

if curl -fsS --max-time 2 "http://127.0.0.1:$BP_PORT/health" >/dev/null 2>&1; then
  echo "ERROR: something already serves port $BP_PORT — refusing to benchmark" >&2
  exit 1
fi

"$BIN/llama-server" "${ARGS[@]}" > "results/raw/${TAG}-server.log" 2>&1 &
SRV=$!
cleanup() { kill "$SRV" 2>/dev/null; wait "$SRV" 2>/dev/null; }
trap cleanup EXIT

echo -n "loading"
for _ in $(seq 1 180); do
  curl -fsS --max-time 2 "http://127.0.0.1:$BP_PORT/health" >/dev/null 2>&1 && { echo " up"; break; }
  kill -0 "$SRV" 2>/dev/null || { echo; echo "server died — see results/raw/${TAG}-server.log" >&2; tail -20 "results/raw/${TAG}-server.log" >&2; exit 1; }
  printf '.'; sleep 1
done

# Confirm the runtime really allocated the requested capacity.
PROPS=$(curl -fsS "http://127.0.0.1:$BP_PORT/props")
NCTX=$(python3 -c 'import json,sys
d=json.load(sys.stdin); g=d.get("default_generation_settings",{})
print(g.get("params",{}).get("n_ctx") or g.get("n_ctx") or d.get("n_ctx"))' <<<"$PROPS")
echo "runtime n_ctx = $NCTX"
if [[ "$NCTX" != "$CTX" ]]; then
  echo "ERROR: runtime context $NCTX != requested $CTX" >&2; exit 1
fi

HW=/sys/class/drm/card1/device/hwmon/hwmon1
python3 scripts/bench_client.py \
  --port "$BP_PORT" --server-pid "$SRV" --target "$TARGET" --gen "$GEN" \
  --reps "$REPS" --warmup "$WARMUP" --hwmon "$HW" \
  --out "results/raw/${TAG}.json" \
  --meta "gpu=AMD Radeon RX 580 8GB (Polaris 20, RADV)" \
  --meta "model=Mellum2.1-12B-A2.5B-Thinking" \
  --meta "quantization=$QUANT" \
  --meta "backend=$BACKEND" \
  --meta "backend_version=$BVER" \
  --meta "context_capacity=$CTX" \
  --meta "gpu_layers=99 (ncmoe=$NCMOE)" \
  --meta "spec=$SPEC" \
  --meta "cmd=llama-server ${ARGS[*]}"
RC=$?
echo "server log: results/raw/${TAG}-server.log"
exit $RC
