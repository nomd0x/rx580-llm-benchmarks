#!/usr/bin/env bash
# Runs both official context sizes for one backend, sequentially.
#   ./scripts/run_official.sh stock
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1
BACKEND=${1:-stock}
echo "########## OFFICIAL 4096 (chatbot) — $BACKEND ##########"
./scripts/benchmark.sh --ctx 4096 --reps 5 --warmup 1 --backend "$BACKEND"
# The 64K configuration is NOT the 4K one with a bigger -c: micro-batch 512/256/128 hang
# this GPU during prefill (see README). -ub 64 with one more MoE layer's experts on the CPU
# is the configuration that completes. Do not "clean this up" back to -ub 512.
echo "########## OFFICIAL 65536 (agent) — $BACKEND ##########"
./scripts/benchmark.sh --ctx 65536 --reps 5 --warmup 1 --backend "$BACKEND" \
  --ncmoe 8 -- -ub 64
echo "########## ALL DONE — $BACKEND ##########"
