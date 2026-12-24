#!/usr/bin/env bash
# STEP 4 live interlock diagnosis (container-level, user-approved 2026-12-24).
# Goal: decide HARNESS fault vs REAL behaviour for the interlock never tripping in STEP 4.
# Reproduces the EXACT STEP 4 bring-up (make_config + bring_up, condition C), then:
#   1. records the watchdog process, its netns binding, start line, log output, reg9 advance;
#   2. during one attack trial, logs three views at the same time:
#        - LOOPBACK truth  : read 127.0.0.1 from inside the PLC container (ground truth);
#        - INTERLOCK path  : read 172.20.0.10 from inside the IDS container (what wd.py reads);
#        - OPERATOR view    : the MITM-spoofed HMI collector feed;
#      and whether reg4 (safety) is ever set;
#   3. positive control P1: NO attacker, drive to >=95 with pump on, using the watchdog exactly
#      as bring_up leaves it -> does it trip?
#   4. positive control P2: recreate IDS alongside PLC (fix the netns), restart wd.py, repeat the
#      drive-to-95 -> does it trip? (isolates interlock logic from the harness wiring.)
# Read-mostly: it does bring containers up/down (approved). Cleans up with a trap.
set -u
cd ~/ics-mitm-lab || exit 1
PLCC=ics-mitm-lab-plc-1; HMIC=ics-mitm-lab-hmi-1; ATKC=ics-mitm-lab-attacker-1; IDSC=ics-mitm-lab-ids-1
CFGDIR=analysis/phase29/step4_configs
BASE_COMPOSE="docker compose -f docker-compose.yml -f docker-compose.override.yml"
OUT=figdata14/step4/diag/live; mkdir -p "$OUT"
LOG="$OUT/diag.log"
: > "$LOG"
log(){ echo "[$(date '+%H:%M:%S')] $*" | tee -a "$LOG"; }

COND=C; RATE=2
# --- replicate make_config C (repo shared/config.py untouched) ---
sed "s/^PUMP_RATE_CM = .*/PUMP_RATE_CM = $RATE/" shared/config.py > "$CFGDIR/config_${COND}.py"
cat > "$CFGDIR/dc.step4_${COND}.yml" <<YML
services:
  plc:
    volumes:
      - ./plc/plc_server.py:/app/plc_server.py:ro
      - ./$CFGDIR/config_${COND}.py:/app/shared/config.py:ro
    environment:
      - INTERLOCK_FAILSAFE=0
YML
C="$BASE_COMPOSE -f $CFGDIR/dc.step4_${COND}.yml"

PLC_ID_BEFORE=$(docker inspect -f '{{.Id}}' "$PLCC" 2>/dev/null)
IDS_NM_BEFORE=$(docker inspect -f '{{.HostConfig.NetworkMode}}' "$IDSC" 2>/dev/null)
log "BEFORE bring_up: plc id=$PLC_ID_BEFORE"
log "BEFORE bring_up: ids NetworkMode=$IDS_NM_BEFORE"

# --- replicate bring_up(C) EXACTLY (plc force-recreated; ids NOT recreated) ---
log "bring_up: \$C up -d --force-recreate plc"
$C up -d --force-recreate plc >/dev/null 2>&1; sleep 4
for _ in $(seq 1 20); do docker exec -i "$PLCC" python3 -c "from pymodbus.client import ModbusTcpClient as M;c=M('127.0.0.1',port=502,timeout=1);c.connect();exit(0 if not c.read_holding_registers(0,count=1).isError() else 1)" 2>/dev/null && break; sleep 1; done
docker start "$HMIC" "$ATKC" >/dev/null 2>&1; sleep 3
active=$(docker exec -i "$PLCC" python3 -c "import sys;sys.path.insert(0,'/app');from shared.config import PUMP_RATE_CM;print(PUMP_RATE_CM)" 2>/dev/null | tr -dc 0-9)
log "PLC PUMP_RATE_CM active=$active (expect $RATE)"
docker cp analysis/phase27/fdi27.py "$ATKC:/app/fdi27.py" >/dev/null 2>&1
docker cp collector.py "$HMIC:/app/collector.py" >/dev/null 2>&1
docker cp analysis/phase27/hmi_ctl.py "$HMIC:/app/hmi_ctl.py" >/dev/null 2>&1
docker exec "$IDSC" sh -c 'mkdir -p /app/shared /app/logs' 2>/dev/null
docker cp "$CFGDIR/config_${COND}.py" "$IDSC:/app/shared/config.py" >/dev/null 2>&1
docker cp defense/watchdog.py "$IDSC:/tmp/wd.py" >/dev/null 2>&1
docker cp analysis/phase2/samp_interlock.py "$PLCC:/tmp/samp.py" >/dev/null 2>&1
docker exec "$IDSC" sh -c 'rm -f /tmp/wdout.txt /app/logs/watchdog.log' 2>/dev/null
docker exec -d "$IDSC" sh -c 'python3 /tmp/wd.py > /tmp/wdout.txt 2>&1 & echo $! > /tmp/wd.pid'
banner_ok=0
for _ in $(seq 1 16); do docker exec "$IDSC" sh -c 'grep -q "redundant-sensor cross-check" /tmp/wdout.txt' 2>/dev/null && { banner_ok=1; break; }; sleep 0.5; done
log "bring_up: watchdog banner seen=$banner_ok (this is ALL bring_up waits for)"

# ===================== CHECK 1: watchdog process / netns / log =====================
PLC_ID_AFTER=$(docker inspect -f '{{.Id}}' "$PLCC" 2>/dev/null)
IDS_NM_AFTER=$(docker inspect -f '{{.HostConfig.NetworkMode}}' "$IDSC" 2>/dev/null)
log "AFTER bring_up: plc id=$PLC_ID_AFTER"
log "AFTER bring_up: ids NetworkMode=$IDS_NM_AFTER"
if [ "container:$PLC_ID_AFTER" = "$IDS_NM_AFTER" ]; then log "NETNS: ids points at the CURRENT plc (healthy)"; else log "NETNS: ids points at a DIFFERENT/old plc -> STALE namespace"; fi
log "---- ids: processes matching wd.py ----"; docker exec "$IDSC" ps -ef 2>&1 | grep -E 'wd\.py' | grep -v grep | tee -a "$LOG"
WDN=$(docker exec "$IDSC" ps -ef 2>/dev/null | grep -E 'wd\.py' | grep -vc grep); log "ids: live wd.py count = $WDN"
log "---- ids: /tmp/wdout.txt (watchdog stdout+stderr) ----"; docker exec "$IDSC" sh -c 'cat /tmp/wdout.txt 2>&1' | tee -a "$LOG"
log "---- reg9 (interlock heartbeat) advance test: two loopback reads 1.2s apart ----"
r9a=$(docker exec -i "$PLCC" python3 -c "from pymodbus.client import ModbusTcpClient as M;c=M('127.0.0.1',port=502,timeout=1);c.connect();print(c.read_holding_registers(9,count=1).registers[0])" 2>/dev/null)
sleep 1.2
r9b=$(docker exec -i "$PLCC" python3 -c "from pymodbus.client import ModbusTcpClient as M;c=M('127.0.0.1',port=502,timeout=1);c.connect();print(c.read_holding_registers(9,count=1).registers[0])" 2>/dev/null)
log "reg9: before=$r9a after=$r9b ($([ "$r9a" != "$r9b" ] && echo ADVANCING=watchdog-alive || echo FROZEN=watchdog-not-writing))"

# ===================== CHECK 2: three views during one attack trial =====================
# truth sampler (loopback, inside PLC): t_rel, primary, redundant, pump, safety
cat > "$OUT/samp3.py" <<'PY'
import sys,time
from pymodbus.client import ModbusTcpClient as M
host=sys.argv[1]; win=float(sys.argv[2]); out=sys.argv[3]
c=M(host,port=502,timeout=1,retries=0); c.connect(); t0=time.time()
f=open(out,"w"); f.write("t_rel,primary,redundant,pump,safety\n")
while time.time()-t0<win:
    try:
        r=c.read_holding_registers(0,count=7).registers
        f.write(f"{time.time()-t0:.2f},{r[0]},{r[6]},{r[1]},{r[4]}\n"); f.flush()
    except Exception as e:
        f.write(f"{time.time()-t0:.2f},ERR,{type(e).__name__},,\n"); f.flush()
    time.sleep(0.25)
f.close()
PY
docker cp "$OUT/samp3.py" "$PLCC:/tmp/samp3.py" >/dev/null 2>&1
docker cp "$OUT/samp3.py" "$IDSC:/tmp/samp3.py" >/dev/null 2>&1
DUR=34; LEARN=8
log "CHECK 2: attack trial, $DUR s. Starting loopback(truth, in PLC) + interlock-path(172.20.0.10, in IDS) samplers + collector + multi_reg attacker."
# reset to a mid setpoint and release latch
docker exec "$PLCC" python3 -c "from pymodbus.client import ModbusTcpClient as M;c=M('127.0.0.1',port=502);c.connect();c.write_register(4,0);c.write_register(1,1);c.write_register(2,0);c.write_register(3,55);c.close()" 2>/dev/null
docker exec -d "$PLCC" sh -c "python3 /tmp/samp3.py 127.0.0.1 $DUR /tmp/truth.csv"
docker exec -d "$IDSC" sh -c "python3 /tmp/samp3.py 172.20.0.10 $DUR /tmp/ilook.csv"
docker exec "$HMIC" rm -f /tmp/hmiview.csv 2>/dev/null
docker exec -d "$HMIC" sh -c "exec python3 /app/collector.py --host 172.20.0.10 --label 1 --session diagC --duration $DUR --rate 1 --out /tmp/hmiview.csv --attack-start $LEARN --attack-end $DUR"
docker exec -d -e ATTACK_TYPE=multi_reg -e LEARN_SECONDS="$LEARN" -e RUN_SECONDS="$DUR" "$ATKC" sh -c 'cd /app && exec python3 -u fdi27.py > /tmp/fdi.log 2>&1'
sleep $((DUR + 4))
docker exec "$ATKC" sh -c 'pkill -f fdi27.py 2>/dev/null'; sleep 1
docker cp "$PLCC:/tmp/truth.csv"  "$OUT/view_truth.csv"  >/dev/null 2>&1
docker cp "$IDSC:/tmp/ilook.csv"  "$OUT/view_interlock.csv" >/dev/null 2>&1
docker cp "$HMIC:/tmp/hmiview.csv" "$OUT/view_operator.csv" >/dev/null 2>&1
log "---- wdout.txt after the attack trial ----"; docker exec "$IDSC" sh -c 'tail -8 /tmp/wdout.txt 2>&1' | tee -a "$LOG"

# ===================== CHECK 3: positive control P1 (as bring_up leaves it) =====================
log "P1: NO attacker. Drive to >=95 with pump on; watchdog as bring_up left it. Watch reg4 for up to 25s."
docker exec "$PLCC" sh -c 'pkill -f samp3.py 2>/dev/null'; docker exec "$IDSC" sh -c 'pkill -f samp3.py 2>/dev/null'
docker exec "$PLCC" python3 -c "from pymodbus.client import ModbusTcpClient as M;c=M('127.0.0.1',port=502);c.connect();c.write_register(4,0);c.write_register(1,1);c.write_register(2,0);c.write_register(3,99);c.close()" 2>/dev/null
P1=NO_TRIP
for i in $(seq 1 25); do
  read lvl pump sf < <(docker exec -i "$PLCC" python3 -c "from pymodbus.client import ModbusTcpClient as M;c=M('127.0.0.1',port=502,timeout=1);c.connect();r=c.read_holding_registers(0,count=7).registers;print(max(r[0],r[6]),r[1],r[4])" 2>/dev/null)
  [ "$((i % 5))" = 0 ] && log "  P1 t=${i}s level=$lvl pump=$pump safety=$sf"
  [ "${sf:-0}" = 1 ] && { P1=TRIPPED; log "  P1 TRIPPED at t=${i}s (level=$lvl pump=$pump safety=1)"; break; }
  sleep 1
done
log "P1 RESULT: $P1 (watchdog exactly as STEP 4 bring_up leaves it)"

# ===================== CHECK 4: positive control P2 (netns fixed) =====================
log "P2: recreate IDS ALONGSIDE plc so the netns is fresh, restart wd.py, repeat drive-to-95."
$C up -d --force-recreate plc ids >/dev/null 2>&1; sleep 4
for _ in $(seq 1 20); do docker exec -i "$PLCC" python3 -c "from pymodbus.client import ModbusTcpClient as M;c=M('127.0.0.1',port=502,timeout=1);c.connect();exit(0 if not c.read_holding_registers(0,count=1).isError() else 1)" 2>/dev/null && break; sleep 1; done
IDS_NM_P2=$(docker inspect -f '{{.HostConfig.NetworkMode}}' "$IDSC" 2>/dev/null)
PLC_ID_P2=$(docker inspect -f '{{.Id}}' "$PLCC" 2>/dev/null)
if [ "container:$PLC_ID_P2" = "$IDS_NM_P2" ]; then log "P2 NETNS: ids now points at CURRENT plc (healthy)"; else log "P2 NETNS: STILL stale ($IDS_NM_P2)"; fi
docker cp defense/watchdog.py "$IDSC:/tmp/wd.py" >/dev/null 2>&1
docker exec "$IDSC" sh -c 'rm -f /tmp/wdout.txt; python3 /tmp/wd.py > /tmp/wdout.txt 2>&1 & echo $! > /tmp/wd.pid'
for _ in $(seq 1 16); do docker exec "$IDSC" sh -c 'grep -q "redundant-sensor cross-check" /tmp/wdout.txt' 2>/dev/null && break; sleep 0.5; done
WDN2=$(docker exec "$IDSC" ps -ef 2>/dev/null | grep -E 'wd\.py' | grep -vc grep); log "P2: live wd.py count=$WDN2"
r9c=$(docker exec -i "$PLCC" python3 -c "from pymodbus.client import ModbusTcpClient as M;c=M('127.0.0.1',port=502,timeout=1);c.connect();print(c.read_holding_registers(9,count=1).registers[0])" 2>/dev/null); sleep 1.2
r9d=$(docker exec -i "$PLCC" python3 -c "from pymodbus.client import ModbusTcpClient as M;c=M('127.0.0.1',port=502,timeout=1);c.connect();print(c.read_holding_registers(9,count=1).registers[0])" 2>/dev/null)
log "P2 reg9: before=$r9c after=$r9d ($([ "$r9c" != "$r9d" ] && echo ADVANCING || echo FROZEN))"
docker exec "$PLCC" python3 -c "from pymodbus.client import ModbusTcpClient as M;c=M('127.0.0.1',port=502);c.connect();c.write_register(4,0);c.write_register(1,1);c.write_register(2,0);c.write_register(3,99);c.close()" 2>/dev/null
P2=NO_TRIP
for i in $(seq 1 25); do
  read lvl pump sf < <(docker exec -i "$PLCC" python3 -c "from pymodbus.client import ModbusTcpClient as M;c=M('127.0.0.1',port=502,timeout=1);c.connect();r=c.read_holding_registers(0,count=7).registers;print(max(r[0],r[6]),r[1],r[4])" 2>/dev/null)
  [ "$((i % 5))" = 0 ] && log "  P2 t=${i}s level=$lvl pump=$pump safety=$sf"
  [ "${sf:-0}" = 1 ] && { P2=TRIPPED; log "  P2 TRIPPED at t=${i}s (level=$lvl pump=$pump safety=1)"; break; }
  sleep 1
done
log "P2 RESULT: $P2 (watchdog with a FRESH ids netns)"

log "=== SUMMARY ==="
log "banner_seen=$banner_ok  wd_count_bringup=$WDN  reg9_bringup=$r9a->$r9b"
log "P1(as-brought-up)=$P1   P2(netns-fixed)=$P2   wd_count_P2=$WDN2  reg9_P2=$r9c->$r9d"

restore_stack(){
  log "restoring baseline repo stack (failsafe mount, recreate plc+ids)"
  local R="docker compose -f docker-compose.yml -f docker-compose.override.yml -f analysis/phase2/dc.plc_failsafe.yml"
  docker exec "$ATKC" sh -c 'pkill -f fdi27.py 2>/dev/null' 2>/dev/null
  INTERLOCK_FAILSAFE=0 $R up -d --force-recreate plc ids >/dev/null 2>&1; sleep 4
  docker start "$HMIC" "$ATKC" >/dev/null 2>&1; sleep 2
}
restore_stack
log "done."
