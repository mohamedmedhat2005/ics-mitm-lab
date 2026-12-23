#!/usr/bin/env bash
# Overnight runner for CAMPAIGNS 2 and 3 ONLY (STEP 4 is a separate runner, not started here).
# Detached, resumable. Each sub-runner handles its own per-trial resume, disk<3GB and 02:40
# deadline guards, validity checks and cleanup trap. This wrapper sequences them, restarts the
# stack once on a repeated technical failure, and writes overnight_STATUS.md at the end.
#
# Launch detached:
#   setsid nohup bash analysis/phase29/overnight_run.sh > figdata14/overnight_run.log 2>&1 &
set -u
cd ~/ics-mitm-lab || exit 1
LOGP="figdata14/overnight_run.log"
STATUS="analysis/phase29/overnight_STATUS.md"
N=30; BLK=6                        # STEP 3 interleave block size
COMPOSE="docker compose -f docker-compose.yml -f docker-compose.override.yml -f analysis/phase2/dc.plc_failsafe.yml"
PLCC=ics-mitm-lab-plc-1; IDSC=ics-mitm-lab-ids-1; HMIC=ics-mitm-lab-hmi-1; ATKC=ics-mitm-lab-attacker-1

# 02:40 Cairo deadline (host clock is Cairo). Next 02:40.
DEADLINE=$(date -d '02:40' +%s); NOW=$(date +%s)
[ "$DEADLINE" -le "$NOW" ] && DEADLINE=$(date -d 'tomorrow 02:40' +%s)
export DEADLINE
START_TS=$(date '+%Y-%m-%d %H:%M:%S %Z')

log(){ echo "[$(date '+%m-%d %H:%M:%S')] OVERNIGHT $*"; }

restart_stack(){
  log "restarting stack (technical-failure recovery)"
  INTERLOCK_FAILSAFE=0 $COMPOSE up -d --force-recreate plc ids >/dev/null 2>&1; sleep 4
  for _ in $(seq 1 20); do docker exec -i "$PLCC" python3 -c "from pymodbus.client import ModbusTcpClient as M;c=M('127.0.0.1',port=502,timeout=1);c.connect();exit(0 if not c.read_holding_registers(0,count=1).isError() else 1)" 2>/dev/null && break; sleep 1; done
  docker start "$HMIC" "$ATKC" >/dev/null 2>&1; sleep 3
}

disk_ok(){ local a; a=$(df -m --output=avail / | tail -1 | tr -dc 0-9); [ "${a:-9999}" -ge 3000 ]; }

write_status(){
  { echo "# Overnight run STATUS (campaigns 2 and 3)"; echo
    echo "- start: $START_TS"
    echo "- end:   $(date '+%Y-%m-%d %H:%M:%S %Z')"
    echo "- deadline (02:40 Cairo, no new trial after): $(date -d @"$DEADLINE" '+%Y-%m-%d %H:%M:%S %Z')"
    echo
    echo "## STEP 2 (figdata14/step2) -- Arm G, Arm L, benign L"
    for p in G L LB; do
      local done inv
      done=$(ls figdata14/step2/trial_${p}_*.json 2>/dev/null | wc -l)
      inv=$(grep -l '"valid": 0' figdata14/step2/trial_${p}_*.json 2>/dev/null | wc -l)
      echo "- arm $p: ${done} trials saved, ${inv} invalid"
    done
    echo
    echo "## STEP 3 (figdata14/step3) -- arm OFF (FS=0), arm ON (FS=1)"
    for a in OFF ON; do
      local done
      done=$(ls figdata14/step3/arm_${a}/stall_*.json 2>/dev/null | wc -l)
      echo "- arm $a: ${done} trials saved (target $N)"
    done
    echo
    echo "_STEP 4 not started by this runner (separate). Analysis/report pending user review; no push._"
  } > "$STATUS"
  log "wrote $STATUS"
}

cleanup(){ write_status; log "overnight runner exit"; }
trap cleanup EXIT

log "=== OVERNIGHT start (campaigns 2+3). deadline=$(date -d @"$DEADLINE" '+%H:%M %Z') ==="
disk_ok || { log "disk<3GB at start, abort"; exit 1; }

# ---------- CAMPAIGN 2 ----------
if [ "$(date +%s)" -lt "$DEADLINE" ]; then
  log "CAMPAIGN 2: interlock condition (G vs L), n=$N + benign"
  fails=0
  for attempt in 1 2; do
    bash analysis/phase29/step2_interlock.sh "$N" figdata14/step2 0 60 80 && { fails=0; break; }
    fails=$((fails+1)); log "STEP2 attempt $attempt returned non-zero"
    [ "$attempt" = 1 ] && restart_stack
  done
else
  log "past deadline before campaign 2; skipping"
fi

# ---------- CAMPAIGN 3 (interleaved OFF/ON in blocks of $BLK) ----------
if [ "$(date +%s)" -lt "$DEADLINE" ] && disk_ok; then
  log "CAMPAIGN 3: level-matched fail-safe (OFF vs ON), n=$N, blocks of $BLK"
  cum=0
  while [ "$cum" -lt "$N" ]; do
    cum=$((cum+BLK)); [ "$cum" -gt "$N" ] && cum=$N
    for pair in "0 OFF" "1 ON"; do
      set -- $pair; FS=$1; ARM=$2
      [ "$(date +%s)" -ge "$DEADLINE" ] && { log "past deadline, stop campaign 3"; break 2; }
      disk_ok || { log "disk<3GB, stop campaign 3"; break 2; }
      ok=0
      for attempt in 1 2; do
        bash analysis/phase29/step3_failsafe.sh "$FS" "$ARM" "$cum" 45 88 18 && { ok=1; break; }
        log "STEP3 arm $ARM cum=$cum attempt $attempt non-zero"; [ "$attempt" = 1 ] && restart_stack
      done
      [ "$ok" = 0 ] && log "STEP3 arm $ARM cum=$cum failed twice, continuing"
    done
  done
else
  log "past deadline or disk low before campaign 3; skipping"
fi

# ---------- restore a clean baseline stack ----------
log "campaigns done; restoring baseline stack (INTERLOCK_FAILSAFE=0)"
restart_stack
log "=== OVERNIGHT done ==="
