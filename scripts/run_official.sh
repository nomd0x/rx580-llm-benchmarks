#!/usr/bin/env bash
# Runs both official context sizes for one backend, sequentially.
#   ./scripts/run_official.sh stock
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1
BACKEND=${1:-stock}
echo "########## OFFICIAL 4096 (chatbot) — $BACKEND ##########"
./scripts/benchmark.sh --ctx 4096 --reps 5 --warmup 1 --backend "$BACKEND"
echo "########## OFFICIAL 65536 (agent) — $BACKEND ##########"
./scripts/benchmark.sh --ctx 65536 --reps 5 --warmup 1 --backend "$BACKEND"
echo "########## ALL DONE — $BACKEND ##########"
