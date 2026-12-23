#!/usr/bin/env bash
# FIXED re-run of CAMPAIGN 3 (level-matched fail-safe). First a smoke in the order ON, ON, OFF, ON
# (drift only shows after a fail-safe trial, so single trials cannot reveal it): continue only if
# all four start within 78 +/- 2 cm and stall at 88-90 cm. If the smoke fails twice, stop and leave
# it for tomorrow. Then the real campaign: OFF and ON interleaved in small blocks, resumable,
# 02:40 Cairo + disk guards, invalid-run guards inside step3_failsafe.sh (3 in a row / >5 per arm).
set -u
cd ~/ics-mitm-lab || exit 1
N=30; BLK=5
HMIC=ics-mitm-lab-hmi-1; ATKC=ics-mitm-lab-attacker-1
DEADLINE=$(date -d '02:40' +%s); NOW=$(date +%s)
[ "$DEADLINE" -le "$NOW" ] && DEADLINE=$(date -d 'tomorrow 02:40' +%s)
export DEADLINE
STATUSF=figdata14/step3/STATUS.md; export STATUSF
log(){ echo "[$(date '+%m-%d %H:%M:%S')] STEP3-RERUN $*"; }
disk_ok(){ local a; a=$(df -m --output=avail / | tail -1 | tr -dc 0-9); [ "${a:-9999}" -ge 3000 ]; }

restore_stack(){
  log "restoring baseline stack (INTERLOCK_FAILSAFE=0)"
  local C="docker compose -f docker-compose.yml -f docker-compose.override.yml -f analysis/phase2/dc.plc_failsafe.yml"
  INTERLOCK_FAILSAFE=0 $C up -d --force-recreate plc ids >/dev/null 2>&1; sleep 4
  docker start "$HMIC" "$ATKC" >/dev/null 2>&1; sleep 2
  log "=== STEP3 RERUN finished ==="
}
trap restore_stack EXIT

# check that every trial in a smoke metrics.csv has start_ok==1 and stall_ok==1
smoke_dir_ok(){ local d="$1"
  [ -f "$d/metrics.csv" ] || return 1
  # columns: ...,start_ok,stall_ok,container_ok,valid  (start_ok is 4th from last)
  awk -F, 'NR>1{n++; if($(NF-3)!=1 || $(NF-2)!=1) bad++} END{exit (n>0 && bad==0)?0:1}' "$d/metrics.csv"
}

run_smoke(){
  rm -rf smoke/step3fix; mkdir -p smoke/step3fix
  log "SMOKE order ON,ON,OFF,ON"
  OUT_OVERRIDE=smoke/step3fix/on1  bash analysis/phase29/step3_failsafe.sh 1 ON  2 || true   # ON, ON (drift test)
  OUT_OVERRIDE=smoke/step3fix/off1 bash analysis/phase29/step3_failsafe.sh 0 OFF 1 || true   # OFF
  OUT_OVERRIDE=smoke/step3fix/on2  bash analysis/phase29/step3_failsafe.sh 1 ON  1 || true   # ON
  if smoke_dir_ok smoke/step3fix/on1 && smoke_dir_ok smoke/step3fix/off1 && smoke_dir_ok smoke/step3fix/on2; then
    log "SMOKE PASS (all 4 start 78+/-2 and stall 88-90)"; return 0
  fi
  log "SMOKE FAIL"; return 1
}

log "=== STEP3 fixed re-run start (deadline $(date -d @"$DEADLINE" '+%H:%M %Z')) ==="
disk_ok || { log "disk<3GB, abort"; exit 1; }

# --- smoke, retry once ---
sok=0
for attempt in 1 2; do
  [ "$(date +%s)" -ge "$DEADLINE" ] && { log "past deadline before smoke; leaving for tomorrow"; exit 0; }
  run_smoke && { sok=1; break; }
  log "smoke attempt $attempt failed"
done
[ "$sok" = 1 ] || { log "SMOKE failed twice -> STOP, leave STEP 3 for tomorrow"; exit 2; }

# --- real campaign: interleave OFF/ON in blocks of BLK ---
cum=0
while [ "$cum" -lt "$N" ]; do
  cum=$((cum+BLK)); [ "$cum" -gt "$N" ] && cum=$N
  for pair in "0 OFF" "1 ON"; do
    set -- $pair; FS=$1; ARM=$2
    [ "$(date +%s)" -ge "$DEADLINE" ] && { log "past 02:40, stop (resumable tomorrow)"; break 2; }
    disk_ok || { log "disk<3GB, stop"; break 2; }
    bash analysis/phase29/step3_failsafe.sh "$FS" "$ARM" "$cum"
    rc=$?
    [ "$rc" = 7 ] && { log "arm $ARM hit an invalid-run guard (see $STATUSF); stopping campaign"; break 2; }
    [ "$rc" != 0 ] && log "arm $ARM cum=$cum returned rc=$rc"
  done
done
log "=== real campaign loop done ==="
