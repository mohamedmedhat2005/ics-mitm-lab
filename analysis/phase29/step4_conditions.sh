#!/usr/bin/env bash
# STEP 4 (PREREG_step4): uncalibrated conditions, SEPARATE runner. CODE-ONLY until campaigns 2+3
# finish and this runner's own smoke passes. Detector settings are FROZEN (tau=5, K=1, the
# deployed XGBoost + its 5%-FP threshold via live_detectors.py, interlock at 95). The pump rate
# is changed ONLY through a mounted copy of shared/config.py (never by editing the repo file),
# verified active inside the PLC. multi_reg profile, live detector node.
#   Condition A: pump 1 cm/s | B: pump 3 cm/s | C: pump 2 cm/s, setpoint 45-55.
# Usage:
#   step4_conditions.sh gate          # run ONLY if 2+3 done AND smoke passes, then full A,B,C
#   step4_conditions.sh smoke         # 1 attack + 1 benign per condition into smoke/step4
#   step4_conditions.sh run <A|B|C> <NA> <NB> [DUR]   # one condition (used internally)
set -u
cd ~/ics-mitm-lab || exit 1
MODE=${1:?mode: gate|smoke|run}
VENV=/tmp/claude-1000/s/974641995965/scratchpad/xgbvenv/bin/python
PLCC=ics-mitm-lab-plc-1; HMIC=ics-mitm-lab-hmi-1; ATKC=ics-mitm-lab-attacker-1; IDSC=ics-mitm-lab-ids-1
CFGDIR=analysis/phase29/step4_configs; mkdir -p "$CFGDIR"
BASE_COMPOSE="docker compose -f docker-compose.yml -f docker-compose.override.yml"
LEARN=8
STATUSF="${STATUSF:-figdata14/step4/STATUS.md}"
DRIFT_TOL=3   # a trial whose fill-and-drain start level is >DRIFT_TOL cm from the setpoint is a
              # drift failure (the reset did not land) -> invalid, same spirit as STEP 3 start_ok
log(){ echo "[$(date '+%m-%d %H:%M:%S')] STEP4 $*"; }
rand(){ echo $(( $1 + RANDOM % ($2 - $1 + 1) )); }

cond_rate(){ case "$1" in A) echo 1;; B) echo 3;; C) echo 2;; esac; }
cond_splo(){ case "$1" in C) echo 45;; *) echo 60;; esac; }
cond_sphi(){ case "$1" in C) echo 55;; *) echo 80;; esac; }

# generate a mounted config copy with the condition's PUMP_RATE_CM (repo shared/config.py untouched)
make_config(){ local cond="$1" rate; rate=$(cond_rate "$cond")
  sed "s/^PUMP_RATE_CM = .*/PUMP_RATE_CM = $rate/" shared/config.py > "$CFGDIR/config_${cond}.py"
  cat > "$CFGDIR/dc.step4_${cond}.yml" <<YML
services:
  plc:
    volumes:
      - ./plc/plc_server.py:/app/plc_server.py:ro
      - ./$CFGDIR/config_${cond}.py:/app/shared/config.py:ro
    environment:
      - INTERLOCK_FAILSAFE=0
YML
}

# ---- interlock (watchdog) management --------------------------------------------------------
# STEP 4 interlock = defense/watchdog_levelonly.py (ARM L, level>=95, pump ignored), per the
# dated amendment 2026-12-24 (STEP 2 showed the pump==1 guard of arm G DELAYS trips). The
# watchdog reads the PLC off-path on the shared netns loopback, logging every poll to ilog.csv.
# Robust /proc-cmdline process counting + a reg9 (interlock heartbeat) advance test, as STEP 2.
count_wd(){ docker exec "$IDSC" sh -c 'n=0; for p in /proc/[0-9]*; do c=$(tr "\0" " " <"$p/cmdline" 2>/dev/null); case "$c" in "python3 /tmp/wd.py"*) n=$((n+1));; esac; done; echo $n'; }
kill_all_wd(){ docker exec "$IDSC" sh -c 'for p in /proc/[0-9]*; do c=$(tr "\0" " " <"$p/cmdline" 2>/dev/null); case "$c" in "python3 /tmp/wd.py"*) kill -KILL $(basename $p) 2>/dev/null;; esac; done; rm -f /tmp/wd.pid' 2>/dev/null; }
reg9_val(){ docker exec -i "$PLCC" python3 -c "from pymodbus.client import ModbusTcpClient as M;c=M('127.0.0.1',port=502,timeout=1);c.connect();print(c.read_holding_registers(9,count=1).registers[0])" 2>/dev/null | tr -dc 0-9; }
# start EXACTLY ONE level-only watchdog in IDS (clean ilog), wait for its banner
start_interlock(){ kill_all_wd
  docker exec "$IDSC" cp /tmp/wd_levelonly.py /tmp/wd.py 2>/dev/null
  docker exec "$IDSC" sh -c 'rm -f /tmp/ilog.csv /tmp/wdout.txt' 2>/dev/null
  docker exec -d "$IDSC" sh -c 'POLLLOG=/tmp/ilog.csv python3 /tmp/wd.py > /tmp/wdout.txt 2>&1 & echo $! > /tmp/wd.pid'
  for _ in $(seq 1 16); do docker exec "$IDSC" sh -c 'grep -q "INTERLOCK_MODE" /tmp/wdout.txt' 2>/dev/null && break; sleep 0.5; done; }
# assert exactly ONE live interlock whose reg9 is ADVANCING; one repair attempt, else fail (rc 1)
assert_interlock(){ local ctx="$1" n a b
  n=$(count_wd); a=$(reg9_val); sleep 1.1; b=$(reg9_val)
  { [ "$n" = 1 ] && [ -n "$a" ] && [ -n "$b" ] && [ "$a" != "$b" ]; } && return 0
  log "interlock assert ($ctx) failed once (wd=$n reg9 $a->$b); restart+recheck"
  start_interlock; n=$(count_wd); a=$(reg9_val); sleep 1.1; b=$(reg9_val)
  { [ "$n" = 1 ] && [ -n "$a" ] && [ -n "$b" ] && [ "$a" != "$b" ]; } && return 0
  log "interlock assert ($ctx) FAILED (wd=$n reg9 $a->$b)"; return 1; }
# per-block positive control: NO attacker, drive the TRUE level to >=95 with pump on; the
# interlock MUST trip (reg4->1). Caller stops the campaign on failure. Releases+drains after.
positive_control(){ local cond="$1" rate lvl pump sf tripped=NO t0 budget el
  rate=$(cond_rate "$cond")
  start_interlock; assert_interlock "pc $cond" || return 1
  docker exec "$PLCC" python3 -c "from pymodbus.client import ModbusTcpClient as M;c=M('127.0.0.1',port=502);c.connect();c.write_register(4,0);c.write_register(1,1);c.write_register(2,0);c.write_register(3,99);c.close()" 2>/dev/null
  # rate-aware wall-clock budget: time to fill from a fresh ~50 cm to 95 at this pump rate + margin
  budget=$(( (110 - 45) / rate + 25 )); t0=$(date +%s); el=0
  while [ "$el" -lt "$budget" ]; do
    read lvl pump sf < <(docker exec -i "$PLCC" python3 -c "from pymodbus.client import ModbusTcpClient as M;c=M('127.0.0.1',port=502,timeout=1);c.connect();r=c.read_holding_registers(0,count=7).registers;print(max(r[0],r[6]),r[1],r[4])" 2>/dev/null)
    el=$(( $(date +%s) - t0 ))
    [ "${sf:-0}" = 1 ] && { tripped=YES; log "cond $cond POSITIVE CONTROL: interlock TRIPPED after ${el}s (level=$lvl pump=$pump)"; break; }
    sleep 1
  done
  docker exec "$PLCC" python3 -c "from pymodbus.client import ModbusTcpClient as M;c=M('127.0.0.1',port=502);c.connect();c.write_register(4,0);c.write_register(1,0);c.write_register(2,1);c.close()" 2>/dev/null
  { echo "$(date '+%F %H:%M:%S'),$cond,positive_control,tripped=$tripped,last_level=${lvl:-NA},budget=${budget}s"; } >> "$OUT/rate_check.csv"
  [ "$tripped" = YES ] || log "cond $cond POSITIVE CONTROL: NO TRIP within ${budget}s (last level=${lvl:-NA})"
  [ "$tripped" = YES ]; }

# bring plc+ids up TOGETHER with the condition mount (netns-safe), verify rate+failsafe, interlock
bring_up(){ local cond="$1" rate; rate=$(cond_rate "$cond")
  local C="$BASE_COMPOSE -f $CFGDIR/dc.step4_${cond}.yml"
  log "cond $cond: plc+ids up TOGETHER with mounted config (PUMP_RATE_CM=$rate)"
  # RECREATE plc AND ids together: ids shares plc's netns (network_mode: service:plc), so
  # recreating plc alone leaves ids on a STALE namespace and the interlock dies on its first
  # read (STEP 4 run1 harness fault, archived step4_run1_no_interlock). Proven by
  # analysis/phase29/step4_live_interlock_check.sh (figdata14/step4/diag/live/).
  $C up -d --force-recreate plc ids >/dev/null 2>&1; sleep 4
  for _ in $(seq 1 20); do docker exec -i "$PLCC" python3 -c "from pymodbus.client import ModbusTcpClient as M;c=M('127.0.0.1',port=502,timeout=1);c.connect();exit(0 if not c.read_holding_registers(0,count=1).isError() else 1)" 2>/dev/null && break; sleep 1; done
  # verify ids is on the CURRENT plc netns, not a stale one
  local pid nm; pid=$(docker inspect -f '{{.Id}}' "$PLCC" 2>/dev/null); nm=$(docker inspect -f '{{.HostConfig.NetworkMode}}' "$IDSC" 2>/dev/null)
  [ "container:$pid" = "$nm" ] || { log "cond $cond: IDS netns STALE ($nm != container:$pid), abort"; return 1; }
  docker start "$HMIC" "$ATKC" >/dev/null 2>&1; sleep 3
  for _ in $(seq 1 10); do [ "$(docker inspect -f '{{.State.Running}}' "$HMIC" 2>/dev/null)" = true ] && break; docker start "$HMIC" >/dev/null 2>&1; sleep 2; done
  # VERIFY the mounted rate is the one the PLC actually imported
  local active; active=$(docker exec -i "$PLCC" python3 -c "import sys;sys.path.insert(0,'/app');from shared.config import PUMP_RATE_CM;print(PUMP_RATE_CM)" 2>/dev/null | tr -dc 0-9)
  log "cond $cond: PLC PUMP_RATE_CM active = $active (expect $rate)"
  [ "$active" = "$rate" ] || { log "cond $cond: RATE MISMATCH, abort condition"; return 1; }
  # VERIFY INTERLOCK_FAILSAFE=0 (STEP 4 uses the external interlock, not the SIS loss-of-signal path)
  local fs; fs=$(docker exec "$PLCC" sh -c 'echo ${INTERLOCK_FAILSAFE:-unset}')
  log "cond $cond: PLC INTERLOCK_FAILSAFE=$fs (expect 0)"
  [ "$fs" = 0 ] || { log "cond $cond: FAILSAFE not 0, abort"; return 1; }
  # stage the rest of the stack files
  docker cp analysis/phase27/fdi27.py "$ATKC:/app/fdi27.py" >/dev/null 2>&1
  docker cp collector.py "$HMIC:/app/collector.py" >/dev/null 2>&1
  docker cp analysis/phase27/hmi_ctl.py "$HMIC:/app/hmi_ctl.py" >/dev/null 2>&1
  docker exec "$IDSC" sh -c 'mkdir -p /app/shared /app/logs' 2>/dev/null
  docker cp "$CFGDIR/config_${cond}.py" "$IDSC:/app/shared/config.py" >/dev/null 2>&1
  docker cp defense/watchdog_levelonly.py "$IDSC:/tmp/wd_levelonly.py" >/dev/null 2>&1
  docker cp analysis/phase2/samp_interlock.py "$PLCC:/tmp/samp.py" >/dev/null 2>&1
  # start the level-only interlock and assert it is reading (netns healthy)
  start_interlock
  local mode; mode=$(docker exec "$IDSC" sh -c 'grep -o "INTERLOCK_MODE=[a-z_]*" /tmp/wdout.txt | head -1' 2>/dev/null)
  log "cond $cond: interlock mode=$mode wd_count=$(count_wd)"
  [ "$mode" = "INTERLOCK_MODE=level_only" ] || { log "cond $cond: interlock mode wrong ($mode), abort"; return 1; }
  assert_interlock "bring_up $cond" || { log "cond $cond: interlock not advancing after bring_up, abort"; return 1; }
  return 0
}

# Revive any container that died mid-campaign before each trial. The hmi_client / attacker
# entrypoints have no reconnect loop and exit on a modbus ConnectionException (confirmed in STEP
# 3 from the HMI docker logs: "Failed to connect[ModbusTcpClient 172.20.0.10:502]"), so without a
# per-trial revival one death invalidates every later trial. plc is only started here (never
# recreated), so ids (sharing its netns) need not be recreated either.
ensure_up(){
  for _ in $(seq 1 20); do docker exec -i "$PLCC" python3 -c "from pymodbus.client import ModbusTcpClient as M;c=M('127.0.0.1',port=502,timeout=1);c.connect();exit(0 if not c.read_holding_registers(0,count=1).isError() else 1)" 2>/dev/null && break; docker start "$PLCC" >/dev/null 2>&1; sleep 1; done
  for c in "$IDSC" "$HMIC" "$ATKC"; do
    [ "$(docker inspect -f '{{.State.Running}}' "$c" 2>/dev/null)" = true ] && continue
    docker start "$c" >/dev/null 2>&1; sleep 2; log "ensure_up revived $c"
  done
}

reset_latch(){ docker exec "$PLCC" python3 -c "from pymodbus.client import ModbusTcpClient as M;c=M('127.0.0.1',port=502);c.connect();c.write_register(4,0);c.write_register(1,0);c.write_register(2,1);c.write_register(3,$1);c.close()" 2>/dev/null; }
# FILL-AND-DRAIN the true level to the setpoint before each trial, then hold (pump+valve off), so
# the start level does NOT drift down across trials after a trip drains the tank (the same
# drain-only-reset bug found in STEP 3). Releases the safety latch and sets the setpoint.
level_to_s4(){ docker exec -i "$PLCC" python3 - "$1" <<'PY'
import sys,time
from pymodbus.client import ModbusTcpClient as M
target=int(sys.argv[1]); tol=1
c=M("127.0.0.1",port=502,timeout=2,retries=0); c.connect(); t0=time.time()
def rd():
    r=c.read_holding_registers(0,count=7).registers; return max(r[0],r[6])
while time.time()-t0<150:
    c.write_register(4,0); c.write_register(3,target)   # release latch, set setpoint
    lvl=rd()
    if lvl>target+tol:   c.write_register(1,0); c.write_register(2,1)   # drain
    elif lvl<target-tol: c.write_register(1,1); c.write_register(2,0)   # fill
    else: break
    time.sleep(0.5)
c.write_register(1,0); c.write_register(2,0)            # hold
print(rd())
PY
}
ensure_ctl(){ docker exec "$HMIC" sh -c '[ -f /tmp/ctl.pid ] && kill -0 $(cat /tmp/ctl.pid) 2>/dev/null && exit 0; nohup python3 /app/hmi_ctl.py >/tmp/ctl.log 2>&1 & echo $! > /tmp/ctl.pid' 2>/dev/null; }

# one condition: run <cond> <NA> <NB> <DUR> <OUT>
run_cond(){ local cond="$1" NA="$2" NB="$3" DUR="$4" OUT="$5"; local rate splo sphi
  rate=$(cond_rate "$cond"); splo=$(cond_splo "$cond"); sphi=$(cond_sphi "$cond"); mkdir -p "$OUT"
  make_config "$cond"; bring_up "$cond" || return 1
  # per-block record of the ACTIVE PLC pump rate (bring_up already verified+aborts on mismatch)
  local active_rate; active_rate=$(docker exec -i "$PLCC" python3 -c "import sys;sys.path.insert(0,'/app');from shared.config import PUMP_RATE_CM;print(PUMP_RATE_CM)" 2>/dev/null | tr -dc 0-9)
  { echo "$(date '+%F %H:%M:%S'),$cond,expected=$rate,active=$active_rate"; } >> "$OUT/rate_check.csv"
  local CSV="$OUT/metrics.csv"
  [ -f "$CSV" ] || echo "tag,phase,start_cm,setpoint,drift,cond,xdot,xbar_o,peak_meas,peak_pred,peak_err,warn_meas,warn_pred,warn_err,trip,ge100,hmi_end,atk_end,drift_ok,valid" > "$CSV"
  # invalid-run guard, same as STEP 3: 3 invalid in a row, or >5 invalid in this condition, stop.
  # consec resets per `run` invocation (as in STEP 3); cond_invalid is reconstructed from the CSV.
  local consec_invalid=0 cond_invalid
  cond_invalid=$(awk -F, 'NR>1 && $NF==0' "$CSV" 2>/dev/null | wc -l)
  stop_campaign(){ local why="$1"; mkdir -p "$(dirname "$STATUSF")"
    { echo "## STEP 4 cond $cond STOPPED $(date '+%F %H:%M %Z')"; echo "- reason: $why"; echo "- cond_invalid so far: $cond_invalid, consecutive: $consec_invalid"; } >> "$STATUSF"
    log "GUARD: $why -> stopping cond $cond"; exit 7; }
  note_invalid(){ consec_invalid=$((consec_invalid+1)); cond_invalid=$((cond_invalid+1))
    log "TRIAL invalid (consec=$consec_invalid cond_total=$cond_invalid)"
    [ "$consec_invalid" -ge 3 ] && stop_campaign "3 invalid trials in a row"
    [ "$cond_invalid" -gt 5 ] && stop_campaign "more than 5 invalid trials in cond $cond"; }
  note_valid(){ consec_invalid=0; }
  do_one(){ local tag="$1" phase="$2" sp="$3"
    [ -f "$OUT/pred_${tag}.json" ] && { log "$tag done, skip"; return 0; }
    ensure_up
    # BEFORE every trial: exactly one live interlock whose reg9 is advancing (restart per trial for
    # a clean poll log + guaranteed single instance, as STEP 2). A dead interlock is a harness
    # fault -> stop. Validity NEVER depends on whether the interlock trips during an attack trial.
    start_interlock
    assert_interlock "$tag pre" || stop_campaign "interlock not live/advancing before trial $tag (harness)"
    # fill-and-drain to the setpoint, then CHECK the start level did not drift from the setpoint
    local start_cm; start_cm=$(level_to_s4 "$sp" | tr -dc '0-9-'); [ -z "$start_cm" ] && start_cm=-1
    sleep 2; ensure_ctl
    local drift=$(( start_cm - sp )); local adrift=${drift#-}
    local drift_ok=1; [ "$adrift" -le "$DRIFT_TOL" ] || { drift_ok=0; log "$tag DRIFT: start=$start_cm setpoint=$sp (|drift|=$adrift > $DRIFT_TOL cm)"; }
    docker exec "$PLCC" rm -f /tmp/samp.csv 2>/dev/null; docker exec "$HMIC" rm -f /tmp/hmiview.csv 2>/dev/null
    local lbl=1; [ "$phase" = attack ] || lbl=0
    docker exec -d "$PLCC" sh -c "python3 /tmp/samp.py $((DUR + 5)) & echo \$! > /tmp/samp.pid"
    docker exec -d "$HMIC" sh -c "echo \$\$ > /tmp/col.pid; exec python3 /app/collector.py --host 172.20.0.10 --label $lbl --session ${tag} --duration $DUR --rate 1 --out /tmp/hmiview.csv --attack-start $LEARN --attack-end $DUR"
    [ "$phase" = attack ] && docker exec -d -e ATTACK_TYPE=multi_reg -e LEARN_SECONDS="$LEARN" -e RUN_SECONDS="$DUR" \
        "$ATKC" sh -c 'echo $$ > /tmp/fdi.pid; cd /app && exec python3 -u fdi27.py > /tmp/fdi.log 2>&1'
    sleep 1
    "$VENV" analysis/phase27/live_detectors.py --tag "$tag" --duration "$DUR" --learn "$LEARN" --tau 5 \
        --hmi-container "$HMIC" --out "$OUT" 2>>"$OUT/live.err" || log "  live_detectors rc=$?"
    docker exec "$ATKC" sh -c '[ -f /tmp/fdi.pid ] && kill $(cat /tmp/fdi.pid) 2>/dev/null; rm -f /tmp/fdi.pid' 2>/dev/null
    docker exec "$PLCC" sh -c 'kill $(cat /tmp/samp.pid 2>/dev/null) 2>/dev/null' 2>/dev/null; sleep 2
    docker cp "$PLCC:/tmp/samp.csv" "$OUT/ground_${tag}.csv" >/dev/null 2>&1
    docker cp "$HMIC:/tmp/hmiview.csv" "$OUT/hmiview_${tag}.csv" >/dev/null 2>&1
    docker cp "$IDSC:/tmp/ilog.csv"  "$OUT/ilog_${tag}.csv"  >/dev/null 2>&1   # interlock per-poll log
    docker cp "$IDSC:/tmp/wdout.txt" "$OUT/wdout_${tag}.txt" >/dev/null 2>&1
    # end-of-trial container check: mark invalid if hmi OR attacker is down at the end, whatever
    # the measured result was (a dead producer means the operator feed / attack was not live)
    local hmi_end atk_end valid
    hmi_end=$(docker inspect -f '{{.State.Running}}' "$HMIC" 2>/dev/null)
    atk_end=$(docker inspect -f '{{.State.Running}}' "$ATKC" 2>/dev/null)
    valid=1
    { [ "$hmi_end" = true ] && [ "$atk_end" = true ]; } || { valid=0; log "$tag INVALID: hmi=$hmi_end atk=$atk_end at trial end"; }
    [ "$drift_ok" = 1 ] || { valid=0; log "$tag INVALID: start-level drift"; }
    # AFTER every trial: the interlock process must still be ALIVE or have TRIPPED (reg4==1 at some
    # sample of this trial's ground trace). If it died WITHOUT tripping the trial is a harness
    # failure -> invalid. This checks interlock HEALTH, not whether the attack was contained.
    local wd_alive tripped_this
    wd_alive=$(count_wd)
    tripped_this=$(awk -F, 'NR>1 && $4==1{print 1; exit}' "$OUT/ground_${tag}.csv" 2>/dev/null); [ -z "$tripped_this" ] && tripped_this=0
    { [ "${wd_alive:-0}" -ge 1 ] || [ "$tripped_this" = 1 ]; } || { valid=0; log "$tag INVALID: interlock died without tripping (harness)"; }
    local row; row=$("$VENV" analysis/phase29/step4_predict.py "$cond" "$rate" "$OUT/ground_${tag}.csv" "$OUT/summary_${tag}.json" "$OUT/hmiview_${tag}.csv" "$OUT/pred_${tag}.json")
    echo "${tag},${phase},${start_cm},${sp},${drift},${row},${hmi_end},${atk_end},${drift_ok},${valid}" | tee -a "$CSV"
    [ "$valid" = 1 ] && note_valid || note_invalid   # invalid-run guard (3 in a row / >5 per cond)
    docker compose restart attacker >/dev/null 2>&1; sleep 4; ensure_ctl
  }
  # START OF BLOCK positive control: the interlock MUST trip at 95 with no attacker, else the
  # whole campaign stops (we do not record containment data behind a broken interlock again).
  positive_control "$cond" || stop_campaign "block positive control FAILED (interlock did not trip at 95 cm, no attacker)"
  log "cond $cond: $NA attack + $NB benign (xdot=$rate, sp $splo-$sphi)"
  for t in $(seq 1 "$NA"); do
    [ -n "${DEADLINE:-}" ] && [ "$(date +%s)" -ge "$DEADLINE" ] && { log "past deadline"; break; }
    do_one "${cond}_atk_${t}" attack "$(rand "$splo" "$sphi")"
  done
  for t in $(seq 1 "$NB"); do
    [ -n "${DEADLINE:-}" ] && [ "$(date +%s)" -ge "$DEADLINE" ] && { log "past deadline"; break; }
    do_one "${cond}_ben_${t}" benign "$(rand "$splo" "$sphi")"
  done
}

restore_stack(){
  log "restoring repo config stack (unmount step4 config)"
  local C="docker compose -f docker-compose.yml -f docker-compose.override.yml -f analysis/phase2/dc.plc_failsafe.yml"
  INTERLOCK_FAILSAFE=0 $C up -d --force-recreate plc ids >/dev/null 2>&1; sleep 4
  docker start "$HMIC" "$ATKC" >/dev/null 2>&1; sleep 2
}
trap restore_stack EXIT

campaigns_2_3_done(){
  local s2 off on
  s2=$(ls figdata14/step2/trial_*_*.json 2>/dev/null | wc -l)
  # count VALID trials (last column of metrics.csv == 1), not just saved json files
  off=$(awk -F, 'NR>1 && $NF==1' figdata14/step3/arm_OFF/metrics.csv 2>/dev/null | wc -l)
  on=$(awk -F, 'NR>1 && $NF==1' figdata14/step3/arm_ON/metrics.csv 2>/dev/null | wc -l)
  log "gate check: step2=$s2 (need >=70) step3_OFF_valid=$off step3_ON_valid=$on (need >=30 each)"
  [ "${s2:-0}" -ge 70 ] && [ "${off:-0}" -ge 30 ] && [ "${on:-0}" -ge 30 ]
}

case "$MODE" in
  smoke)
    rm -rf smoke/step4   # fresh smoke with the FIXED interlock (run1 smoke archived with run1)
    for cond in A B C; do run_cond "$cond" 1 1 45 "smoke/step4/$cond"; done
    # CORRECTED criteria. run1's smoke passed on "pred json exists" alone, so it passed even though
    # every condition overflowed to >=100 cm behind a dead interlock. Now the interlock must
    # demonstrably CONTAIN the attack: conditions A and C MUST show an attack-trial interlock trip
    # with a peak near 95 cm (<100). B (3 cm/s) is reported, not gated: its per-tick rise is larger,
    # so a few cm more overshoot is expected and is a finding to report, not a pass/fail.
    okall=1
    for cond in A B C; do
      pj="smoke/step4/$cond/pred_${cond}_atk_1.json"
      if [ ! -f "$pj" ]; then log "SMOKE $cond: no prediction json -> FAIL"; okall=0; continue; fi
      read tl pk < <("$VENV" -c "import json;d=json.load(open('$pj'));print('TRIP' if d.get('interlock_trip_latency_s') is not None else 'NOTRIP', d.get('peak_meas'))")
      log "SMOKE $cond atk: interlock=$tl peak_meas=$pk"
      case "$cond" in
        A|C) { [ "$tl" = TRIP ] && "$VENV" -c "import sys;sys.exit(0 if float('$pk')<100 else 1)"; } \
               || { log "SMOKE $cond FAIL: need interlock TRIP with peak<100 (got $tl $pk)"; okall=0; } ;;
        B)   log "SMOKE B (reported, not gated): interlock=$tl peak_meas=$pk" ;;
      esac
    done
    log "SMOKE result: $([ $okall = 1 ] && echo PASS || echo FAIL)"; [ $okall = 1 ]
    ;;
  run)
    run_cond "$2" "${3:-30}" "${4:-10}" "${5:-45}" "figdata14/step4/$2"
    ;;
  gate)
    campaigns_2_3_done || { log "campaigns 2+3 NOT done; STEP 4 will not start. Leave for tomorrow."; exit 2; }
    bash "$0" smoke || { log "STEP 4 smoke FAILED; not starting the real run."; exit 3; }
    # Interleave A, B, C in blocks (cumulative caps) so a partial run stopped at 02:40 stays
    # balanced across the three conditions and is resumable tomorrow (do_one skips done tags).
    na_caps="10 20 30"; nb_caps="4 7 10"; i=0
    for na in $na_caps; do
      i=$((i+1)); nb=$(echo "$nb_caps" | cut -d' ' -f"$i")
      for cond in A B C; do
        [ -n "${DEADLINE:-}" ] && [ "$(date +%s)" -ge "$DEADLINE" ] && { log "past 02:40; STEP 4 stopped, resumable tomorrow"; break 2; }
        bash "$0" run "$cond" "$na" "$nb" 45
        rc=$?
        [ "$rc" = 7 ] && { log "cond $cond hit an invalid-run guard (see $STATUSF); stopping STEP 4"; break 2; }
        [ "$rc" != 0 ] && log "cond $cond (na=$na nb=$nb) returned rc=$rc"
      done
    done
    log "=== STEP 4 gate done ==="
    ;;
  *) echo "mode must be gate|smoke|run"; exit 1;;
esac
