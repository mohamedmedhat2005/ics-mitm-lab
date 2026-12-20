#!/usr/bin/env bash
# Phase 2.7 full collection: train then heldout. RAM is logged synchronously per
# recording by collect.sh into figdata12/ram_collection.log (no background jobs here,
# so run_in_background tracking stays intact).
set -u
cd ~/ics-mitm-lab
mkdir -p figdata12
: > figdata12/ram_collection.log
echo "[$(date +%H:%M:%S)] TRAIN split, reps=${1:-5}"
bash analysis/phase27/collect.sh train "${1:-5}"
echo "[$(date +%H:%M:%S)] HELDOUT split, reps=${2:-2}"
bash analysis/phase27/collect.sh heldout "${2:-2}"
echo "[$(date +%H:%M:%S)] ALL COLLECTION DONE"
echo "train: $(ls figdata12/train/*.csv 2>/dev/null | wc -l) | heldout: $(ls figdata12/heldout/*.csv 2>/dev/null | wc -l)"
echo "RAM peak: $(sort -t= -k3 -n figdata12/ram_collection.log 2>/dev/null | head -1) ... $(awk -F'avail=' '{print $2}' figdata12/ram_collection.log 2>/dev/null | sort -n | head -1) min-avail"
