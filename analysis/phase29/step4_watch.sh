#!/usr/bin/env bash
# Detached watcher: wait until the campaigns-2+3 overnight runner (PID passed as $1) has EXITED,
# then launch the self-guarding STEP 4 gate. Touches NO container while 2+3 run. The gate itself
# re-checks that 2+3 are complete, runs its own smoke, and respects the 02:40 Cairo deadline --
# so if 2+3 did not finish, the smoke fails, or it is past 02:40, STEP 4 is left for tomorrow.
# Launch:
#   setsid nohup bash analysis/phase29/step4_watch.sh <RUNNER_PID> > figdata14/step4_watch.log 2>&1 &
set -u
cd ~/ics-mitm-lab || exit 1
RPID=${1:?runner pid}
DEADLINE=$(date -d '02:40' +%s); NOW=$(date +%s)
[ "$DEADLINE" -le "$NOW" ] && DEADLINE=$(date -d 'tomorrow 02:40' +%s)
export DEADLINE
log(){ echo "[$(date '+%m-%d %H:%M:%S')] STEP4-WATCH $*"; }

log "waiting for campaigns-2+3 runner PID $RPID to exit (deadline $(date -d @"$DEADLINE" '+%H:%M %Z'))"
while kill -0 "$RPID" 2>/dev/null; do
  [ "$(date +%s)" -ge "$DEADLINE" ] && { log "past 02:40 while 2+3 still running; STEP 4 left for tomorrow"; exit 0; }
  sleep 60
done
log "campaigns 2+3 runner has exited; giving the stack 20 s to settle"
sleep 20
if [ "$(date +%s)" -ge "$DEADLINE" ]; then log "past 02:40; STEP 4 left for tomorrow"; exit 0; fi
log "launching STEP 4 gate (it runs its own smoke and only proceeds if 2+3 complete)"
bash analysis/phase29/step4_conditions.sh gate
log "STEP 4 gate returned rc=$? -- done"
