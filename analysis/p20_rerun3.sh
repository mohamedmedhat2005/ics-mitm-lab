#!/usr/bin/env bash
set -u
cd ~/ics-mitm-lab || exit 1
LOG=~/ics-mitm-lab/figdata11/p20_rerun3.log; : > "$LOG"
run(){ echo "===== $(date -Is) START $1 =====" | tee -a "$LOG"; bash "$1" >> "$LOG" 2>&1; echo "===== $(date -Is) END $1 (rc=$?) =====" | tee -a "$LOG"; }
run analysis/p20_interlock_v2.sh
run analysis/p20_liveness_failopen.sh
echo "ALL DONE" | tee -a "$LOG"
