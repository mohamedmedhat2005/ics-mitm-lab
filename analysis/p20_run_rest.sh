#!/usr/bin/env bash
# Driver: run Phase 2.0 experiments 2-5 sequentially (they share the lab
# containers, so never concurrently). Each writes under figdata11/<exp>/.
set -u
cd ~/ics-mitm-lab || exit 1
LOG=~/ics-mitm-lab/figdata11/p20_rest.log; : > "$LOG"
run(){ echo "===== $(date -Is) START $1 =====" | tee -a "$LOG"; bash "$1" >> "$LOG" 2>&1; echo "===== $(date -Is) END $1 (rc=$?) =====" | tee -a "$LOG"; }
run analysis/p20_antiarp.sh
run analysis/p20_interlock.sh
run analysis/p20_dpi_soak.sh
run analysis/p20_liveness_restart.sh
echo "ALL DONE" | tee -a "$LOG"
