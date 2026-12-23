#!/usr/bin/env bash
# Re-run of CAMPAIGN 3 only (STEP 2 already complete, 70 valid). run1 failed from trial ~6 on in
# each arm because the hmi_client/attacker died under the ARP attack and were not revived inside
# an arm; step3_failsafe.sh now calls ensure_up before every trial. Interleaved OFF/ON in blocks
# of 6, resumable, 02:40 Cairo deadline + disk<3GB guards, then restores the baseline stack.
set -u
cd ~/ics-mitm-lab || exit 1
N=30; BLK=6
HMIC=ics-mitm-lab-hmi-1; ATKC=ics-mitm-lab-attacker-1
DEADLINE=$(date -d '02:40' +%s); NOW=$(date +%s)
[ "$DEADLINE" -le "$NOW" ] && DEADLINE=$(date -d 'tomorrow 02:40' +%s)
export DEADLINE
log(){ echo "[$(date '+%m-%d %H:%M:%S')] STEP3-RERUN $*"; }
disk_ok(){ local a; a=$(df -m --output=avail / | tail -1 | tr -dc 0-9); [ "${a:-9999}" -ge 3000 ]; }

restore_stack(){
  log "restoring baseline stack (INTERLOCK_FAILSAFE=0)"
  local C="docker compose -f docker-compose.yml -f docker-compose.override.yml -f analysis/phase2/dc.plc_failsafe.yml"
  INTERLOCK_FAILSAFE=0 $C up -d --force-recreate plc ids >/dev/null 2>&1; sleep 4
  docker start "$HMIC" "$ATKC" >/dev/null 2>&1; sleep 2
  log "=== STEP3 RERUN done ==="
}
trap restore_stack EXIT

log "=== STEP3 rerun start (deadline $(date -d @"$DEADLINE" '+%H:%M %Z')) ==="
disk_ok || { log "disk<3GB, abort"; exit 1; }
cum=0
while [ "$cum" -lt "$N" ]; do
  cum=$((cum+BLK)); [ "$cum" -gt "$N" ] && cum=$N
  for pair in "0 OFF" "1 ON"; do
    set -- $pair; FS=$1; ARM=$2
    [ "$(date +%s)" -ge "$DEADLINE" ] && { log "past deadline, stop"; break 2; }
    disk_ok || { log "disk<3GB, stop"; break 2; }
    ok=0
    for attempt in 1 2; do
      bash analysis/phase29/step3_failsafe.sh "$FS" "$ARM" "$cum" 45 88 18 && { ok=1; break; }
      log "arm $ARM cum=$cum attempt $attempt non-zero"
    done
    [ "$ok" = 0 ] && log "arm $ARM cum=$cum failed twice, continuing"
  done
done
