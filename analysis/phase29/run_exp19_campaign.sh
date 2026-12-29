#!/usr/bin/env bash
# Phase 2.9 Experiment 19 campaign orchestrator: 6 non-nominal conditions x (attack + benign),
# one environmental axis at a time (others nominal). 12 arms x N trials. Nominal is CITED from
# Exp14, not rerun. Shared containers -> arms cannot overlap. Aborts the whole campaign if any arm
# exits non-zero. Launch THIS script in the background; it has no '&' host processes of its own.
# NOT run as part of STEP 1 -- awaits user approval of the regression gate + smoke traces first.
set -u
cd ~/ics-mitm-lab || exit 1
H=analysis/phase29/fullstack_exp19.sh
LOG=figdata14/exp19_campaign.out
N=${1:-30}; DUR=${2:-45}
echo "=== exp19 campaign START $(date) (N=$N DUR=$DUR) ===" | tee "$LOG"

run_arm(){  # name attack noise pump drain delay
  local name=$1 atk=$2 noise=$3 pump=$4 drain=$5 delay=$6
  echo "" | tee -a "$LOG"
  echo "=== ARM $name  atk=$atk noise=$noise pump=$pump drain=$drain delay=$delay  START $(date +%H:%M:%S) ===" | tee -a "$LOG"
  bash "$H" "$name" "$atk" "$noise" "$pump" "$drain" "$delay" "$N" "$DUR" >> "$LOG" 2>&1
  local rc=$?
  if [ "$rc" != 0 ]; then
    echo "=== ABORT: arm $name exited rc=$rc at $(date) -- STOPPING CAMPAIGN ===" | tee -a "$LOG"
    exit "$rc"
  fi
  echo "=== ARM $name DONE rc=0 $(date +%H:%M:%S) ===" | tee -a "$LOG"
}

# axis: noise (pump 2 drain 1 delay none)
run_arm noise2_attack   multi_reg 2 2 1 none
run_arm noise2_benign   none      2 2 1 none
run_arm noise3_attack   multi_reg 3 2 1 none
run_arm noise3_benign   none      3 2 1 none
# axis: flow / pump rate (drain 1 noise 1 delay none)
run_arm flow1_attack    multi_reg 1 1 1 none
run_arm flow1_benign    none      1 1 1 none
run_arm flow3_attack    multi_reg 1 3 1 none
run_arm flow3_benign    none      1 3 1 none
# axis: network delay on the operator (hmi) channel (noise 1 pump 2 drain 1)
run_arm delay30_attack  multi_reg 1 2 1 30
run_arm delay30_benign  none      1 2 1 30
run_arm delay100_attack multi_reg 1 2 1 100
run_arm delay100_benign none      1 2 1 100

# teardown: restore the stock plc (from docker-compose.yml, NOT the exp19 override) so the lab
# returns to its nominal image after the campaign.
echo "" | tee -a "$LOG"
echo "=== restoring stock plc+ids (docker compose up -d --force-recreate plc ids) ===" | tee -a "$LOG"
docker compose up -d --force-recreate plc ids >> "$LOG" 2>&1
echo "=== exp19 campaign DONE $(date) ===" | tee -a "$LOG"
