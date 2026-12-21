#!/bin/bash
# Phase 2.7 step 7 REVIEW item 6: 3-seed robustness runs for GRU, LSTM, CNN.
# seed=42 already exists (the main committed run) for all three archs.
# This runs the two ADDITIONAL seeds (1 and 7) for each arch, sequentially,
# same hyperparameters as the original seed=42 runs (hiddens 8,16,32;
# sel-epochs 5; loro-epochs 8; final-epochs 15).
set -e
cd /home/test/ics-mitm-lab
VENV=/tmp/claude-1000/s/974641995965/scratchpad/xgbvenv/bin/python
COMMON="--hiddens 8,16,32 --sel-epochs 5 --loro-epochs 8 --final-epochs 15"
for arch in cnn gru lstm; do
  for seed in 1 7; do
    tag="${arch}_seed${seed}"
    echo "=== starting $tag at $(date) ==="
    $VENV analysis/phase27/deep_models.py --arch "$arch" --seed "$seed" --tag "$tag" $COMMON \
      > "figdata13/deep/review/${tag}.out" 2>&1
    echo "=== finished $tag at $(date) ==="
  done
done
echo "ALL SEED RUNS DONE at $(date)"
