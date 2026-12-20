#!/usr/bin/env bash
# Phase 2.7 dataset EXPANSION (augment, never overwrite). Four sequential passes:
#   train  Pass A: existing 5 benign + 5 attack types, reps 6..10  -> ~10 reps each
#   train  Pass B: drain (benign diversity), reps 1..10
#   heldout Pass A: existing 5 benign + 5 attack types, reps 3..4  -> ~4 reps each
#   heldout Pass B: drain, reps 1..4
# Genuinely unseen held-out: a separate collection run, no reshuffling of train.
# No top-level background jobs (keeps harness run-tracking intact). All logs synchronous.
set -u
cd ~/ics-mitm-lab || exit 1
EXISTING_BENIGN="baseline setpoint operator restart netem"

echo "[$(date +%H:%M:%S)] EXPAND START"
free -h | awk '/Mem:|Swap:/{print}'

echo "[$(date +%H:%M:%S)] ===== TRAIN pass A (existing types, reps 6-10) ====="
BTYPES="$EXISTING_BENIGN" bash analysis/phase27/collect.sh train 5 6

echo "[$(date +%H:%M:%S)] ===== TRAIN pass B (drain, reps 1-10) ====="
BTYPES="drain" ATYPES="" bash analysis/phase27/collect.sh train 10 1

echo "[$(date +%H:%M:%S)] ===== HELDOUT pass A (existing types, reps 3-4) ====="
BTYPES="$EXISTING_BENIGN" bash analysis/phase27/collect.sh heldout 2 3

echo "[$(date +%H:%M:%S)] ===== HELDOUT pass B (drain, reps 1-4) ====="
BTYPES="drain" ATYPES="" bash analysis/phase27/collect.sh heldout 4 1

echo "[$(date +%H:%M:%S)] EXPAND DONE"
echo "train  recordings: $(ls figdata12/train/*.csv 2>/dev/null | wc -l)"
echo "heldout recordings: $(ls figdata12/heldout/*.csv 2>/dev/null | wc -l)"
