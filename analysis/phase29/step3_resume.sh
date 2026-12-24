#!/usr/bin/env bash
# RESUME of the fixed, level-matched CAMPAIGN 3 to 30 valid trials per arm. Same frozen per-trial
# runner (step3_failsafe.sh), same OFF/ON interleave order in blocks of 5, same validity rules and
# same invalid-run guards. The overnight 02:40 deadline NO LONGER APPLIES (DEADLINE is left unset,
# so step3_failsafe.sh's deadline guard is inert). No smoke re-run: the smoke passed overnight
# (ON,ON,OFF,ON all started 78 +/- 2 and stalled 88-90) and is documented in step3_rerun.log.
# Trials 1-20 per arm already wrote stall_<t>.json and are skipped; this adds trials 21-30.
set -u
cd ~/ics-mitm-lab || exit 1
N=30; BLK=5
HMIC=ics-mitm-lab-hmi-1; ATKC=ics-mitm-lab-attacker-1
STATUSF=figdata14/step3/STATUS.md; export STATUSF
# DEADLINE intentionally NOT exported -> step3_failsafe.sh runs with no night cutoff.
log(){ echo "[$(date '+%m-%d %H:%M:%S')] STEP3-RESUME $*"; }
disk_ok(){ local a; a=$(df -m --output=avail / | tail -1 | tr -dc 0-9); [ "${a:-9999}" -ge 3000 ]; }

restore_stack(){
  log "restoring baseline stack (INTERLOCK_FAILSAFE=0)"
  local C="docker compose -f docker-compose.yml -f docker-compose.override.yml -f analysis/phase2/dc.plc_failsafe.yml"
  INTERLOCK_FAILSAFE=0 $C up -d --force-recreate plc ids >/dev/null 2>&1; sleep 4
  docker start "$HMIC" "$ATKC" >/dev/null 2>&1; sleep 2
  log "=== STEP3 RESUME finished ==="
}
trap restore_stack EXIT

log "=== STEP3 resume start (target $N valid/arm, no deadline) ==="
disk_ok || { log "disk<3GB, abort"; exit 1; }

# real campaign: interleave OFF/ON in blocks of BLK, exactly as the overnight run did
cum=0
while [ "$cum" -lt "$N" ]; do
  cum=$((cum+BLK)); [ "$cum" -gt "$N" ] && cum=$N
  for pair in "0 OFF" "1 ON"; do
    set -- $pair; FS=$1; ARM=$2
    disk_ok || { log "disk<3GB, stop"; break 2; }
    bash analysis/phase29/step3_failsafe.sh "$FS" "$ARM" "$cum"
    rc=$?
    [ "$rc" = 7 ] && { log "arm $ARM hit an invalid-run guard (see $STATUSF); stopping campaign"; break 2; }
    [ "$rc" != 0 ] && log "arm $ARM cum=$cum returned rc=$rc"
  done
done
log "=== resume campaign loop done ==="
