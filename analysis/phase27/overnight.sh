#!/usr/bin/env bash
# Phase 2.7 overnight autonomous orchestrator: step 4 (n=100 full-stack) then step 5 (soak).
# Commits figdata13 before each heavy step and writes a CHECKIN_step*.md per completed step.
# No new-code steps that may need the user (live eval, deep learning) are run here.
set -u
cd ~/ics-mitm-lab || exit 1
VENV=/tmp/claude-1000/s/974641995965/scratchpad/xgbvenv/bin/python
STAMP(){ echo "[$(date '+%F %T')] $*"; }

commit(){ git add -A figdata13 analysis/phase27 paper_numbers.md >/dev/null 2>&1
          git add -f figdata13/n100/*.log figdata13/n100/indep/*.log figdata13/soak/*.log >/dev/null 2>&1
          git commit -q -m "$1" >/dev/null 2>&1 && STAMP "committed: $1" || STAMP "nothing to commit: $1"; }

STAMP "=== overnight start ==="
commit "overnight: pre-step4 snapshot (figdata13 scripts)"

# ---------- STEP 4: n=100 decisive full-stack ----------
STAMP "STEP 4: n=100 full-stack campaign starting"
if bash analysis/phase27/fullstack_n100.sh 100 45 > figdata13/n100/campaign.out 2>&1; then
  STAMP "STEP 4: campaign done; scoring ML + cross-channel"
else
  STAMP "STEP 4: campaign exited rc=$? (scoring whatever was collected)"
fi
"$VENV" analysis/phase27/fullstack_score_ml.py figdata13/n100 > figdata13/n100/score_ml.out 2>&1 || STAMP "STEP4 ML scoring rc=$?"
"$VENV" analysis/phase27/indep_channel_detect.py figdata13/n100 figdata13/n100/indep > figdata13/n100/score_xc.out 2>&1 || STAMP "STEP4 xc scoring rc=$?"
"$VENV" analysis/phase27/write_checkin_n100.py > figdata13/n100/checkin.out 2>&1 || STAMP "STEP4 checkin rc=$?"
commit "overnight: step 4 (n=100 full-stack + cross-channel) done"
STAMP "STEP 4 complete -> figdata13/n100/CHECKIN_step4.md"

# ---------- STEP 5: scaled soak (~5 h) ----------
commit "overnight: pre-step5 snapshot"
STAMP "STEP 5: scaled soak starting (~5 h benign + impairment + restart)"
if bash analysis/phase27/soak.sh 18000 600 9000 1200 6000 > figdata13/soak/soak.out 2>&1; then
  STAMP "STEP 5: soak done; analyzing"
else
  STAMP "STEP 5: soak exited rc=$? (analyzing whatever was recorded)"
fi
"$VENV" analysis/phase27/analyze_soak.py > figdata13/soak/analyze.out 2>&1 || STAMP "STEP5 analysis rc=$?"
commit "overnight: step 5 (scaled soak) done"
STAMP "STEP 5 complete -> figdata13/soak/CHECKIN_step5.md"

STAMP "=== overnight done ==="
