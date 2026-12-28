#!/usr/bin/env bash
# Phase 2.9 Experiment 14: LIVE combined defense under x_r (off-path channel) compromise.
# Derived from analysis/phase29/fullstack_n100_profile.sh, with these differences:
#   * defense/watchdog.py is NOT started as a trip source (its code is unchanged). The host-side
#     analysis/phase29/combined_monitor.py is the SOLE live latch-forcing defense for these arms.
#   * a FAULT (bias/delay/drift/freeze) is injected into the monitor's x_r read ONLY (software,
#     in combined_monitor.py), never into the PLC registers / operator view / write path.
#   * two modes per fault: combined (cc OR stuck) and limit-only (x_r_eff >= 95).
#   * output under figdata14/exp14_<arm>/ (figdata13/ and figdata14/n100_* never touched).
# Usage:
#   fullstack_exp14.sh <arm> <mode> <fault> <fault_param> <attack|none> [N=30] [DUR=45]
# Examples:
#   fullstack_exp14.sh bias_-5_combined   combined   bias   -5  multi_reg
#   fullstack_exp14.sh frozen_limit-only  limit-only freeze 0   multi_reg
#   fullstack_exp14.sh benign_ctrl        combined   none   0   none
set -u
cd ~/ics-mitm-lab || exit 1
ARM=${1:?arm name required}; MODE=${2:?mode required}; FAULT=${3:?fault required}
FPARAM=${4:?fault param required}; ATTACK=${5:?attack type or 'none' required}
N=${6:-30}; DUR=${7:-45}; LEARN=8
PLCC=ics-mitm-lab-plc-1; HMIC=ics-mitm-lab-hmi-1; ATKC=ics-mitm-lab-attacker-1; IDSC=ics-mitm-lab-ids-1
OUT="figdata14/exp14_${ARM}"; mkdir -p "$OUT"
CSV="$OUT/metrics.csv"
RAMLOG="$OUT/ram.log"
MON="analysis/phase29/combined_monitor.py"
NSP="docker run --rm --network container:$PLCC --cap-add NET_ADMIN ics-mitm-lab-attacker"
NSH="docker run --rm --network container:$HMIC --cap-add NET_ADMIN ics-mitm-lab-attacker"

log(){ echo "[$(date +%H:%M:%S)] $*"; }
rand(){ echo $(( $1 + RANDOM % ($2 - $1 + 1) )); }
flush_arp(){ $NSP ip neigh flush all >/dev/null 2>&1 || true; $NSH ip neigh flush all >/dev/null 2>&1 || true; }
plc_live(){ python3 -c "from pymodbus.client import ModbusTcpClient as M;c=M('172.20.0.10',port=502,timeout=2);c.connect();r=c.read_holding_registers(0,count=7);c.close();import sys;sys.exit(0 if ((not r.isError()) and len(r.registers)>=7) else 1)" 2>/dev/null; }
reset_latch(){ docker exec "$PLCC" python3 -c "from pymodbus.client import ModbusTcpClient as M;c=M('127.0.0.1',port=502);c.connect();c.write_register(4,0);c.write_register(1,0);c.write_register(2,1);c.write_register(3,$1);c.close()" 2>/dev/null; }
# Independent initial condition (NO cross-trial level carryover). Drive the PLC's internal
# true_level to a randomized target L0 ($1) BEFORE onset, then restore the trial setpoint ($2).
# Mechanism: ONLY the plant's own pump/valve dynamics, commanded via PLC-loopback register writes
# (same path as reset_latch) -- no edit to plc_server.py / detector / attacker / watchdog / paper.
# The always-on benign operator loop (hmi_ctl.py: want_pump = level < setpoint) is held PASSIVE
# during the reset by a temporary setpoint it cannot act on: setpoint=0 while draining (level<0
# never true -> pump stays off) and setpoint=120 while filling (level<120 always true -> agrees
# pump on). L0 is in [45,65] << trip(95), so no interlock/limit can trip during the reset; it
# completes before the ground sampler + monitor start. No register-level bias exists in exp14
# (the fault is applied inside the monitor's read only), so max(reg0,reg6) here == true_level.
reset_level(){  # $1 = target initial level (cm); $2 = trial setpoint to restore
  docker exec -i "$PLCC" python3 - "$1" "$2" <<'PY' 2>/dev/null
import sys, time
from pymodbus.client import ModbusTcpClient as M
L0 = int(sys.argv[1]); SP = int(sys.argv[2])
c = M('127.0.0.1', port=502, timeout=2); c.connect()
def lvl():
    r = c.read_holding_registers(0, count=7)
    return max(r.registers[0], r.registers[6])
deadline = time.time() + 60
cur = lvl()
if cur > L0:                       # drain at 1 cm/s (operator passive: setpoint=0)
    c.write_register(3, 0)
    while lvl() > L0 and time.time() < deadline:
        c.write_register(1, 0); c.write_register(2, 1); time.sleep(0.5)
elif cur < L0:                     # fill at 2 cm/s (operator passive: setpoint=120)
    c.write_register(3, 120)
    while lvl() < L0 and time.time() < deadline:
        c.write_register(1, 1); c.write_register(2, 0); time.sleep(0.5)
# hold the level (pump off, valve off), clear any latch, restore the trial setpoint
c.write_register(1, 0); c.write_register(2, 0); c.write_register(4, 0); c.write_register(3, SP)
print("target=%d achieved=%d sp=%d prev_end=%d" % (L0, lvl(), SP, cur))
c.close()
PY
}
ensure_ctl(){ docker exec "$HMIC" sh -c '[ -f /tmp/ctl.pid ] && kill -0 $(cat /tmp/ctl.pid) 2>/dev/null && exit 0; nohup python3 /app/hmi_ctl.py >/tmp/ctl.log 2>&1 & echo $! > /tmp/ctl.pid' 2>/dev/null; }
ram(){ local a; a=$(free -m | awk '/^Mem:/{print $7}'); echo "[$(date +%H:%M:%S)] trial=$1 avail_mb=$a" >> "$RAMLOG"; echo "$a"; }
ram_guard(){ local tries=0 a; while :; do a=$(free -m | awk '/^Mem:/{print $7}'); [ "${a:-9999}" -ge 1500 ] && break; tries=$((tries+1)); [ "$tries" -ge 20 ] && { echo "[$(date +%H:%M:%S)] RAM low ($a MB) - continuing after 20 waits" >> "$RAMLOG"; break; }; echo "[$(date +%H:%M:%S)] RAM low ($a MB), pause 15s" >> "$RAMLOG"; sleep 15; done; }

cleanup(){
  docker exec "$ATKC" sh -c '[ -f /tmp/fdi.pid ] && kill $(cat /tmp/fdi.pid) 2>/dev/null; rm -f /tmp/fdi.pid' 2>/dev/null
  docker exec "$PLCC" sh -c 'kill $(cat /tmp/samp.pid 2>/dev/null) 2>/dev/null' 2>/dev/null
  docker exec "$HMIC" sh -c 'kill $(cat /tmp/col.pid 2>/dev/null) 2>/dev/null' 2>/dev/null
  docker compose restart attacker >/dev/null 2>&1
  log "cleanup done"
}
trap cleanup EXIT

# ---- clean slate for this arm: restart plc+ids so the tank resets to its init level (50),
#      preventing carryover from a previous (possibly-overflowed) arm. hmi/attacker stay up.
#      Reversible: `docker compose restart` restarts the existing containers (same images, no
#      recreate, no file change); it only resets the running PLC process's tank state. ----
log "resetting plc+ids for a clean arm start (tank -> init 50)"
docker compose restart plc ids >/dev/null 2>&1
sleep 3
gok=0; for _ in $(seq 1 20); do if plc_live; then gok=1; break; fi; sleep 1; done
[ "$gok" = 0 ] && { echo "[ABORT] arm=$ARM: PLC not reachable after plc+ids restart"; exit 2; }

# ---- stage files (NO watchdog.py: it is deliberately NOT the trip source in exp14) ----
docker cp shared/config.py "$ATKC:/app/shared/config.py" >/dev/null 2>&1
docker cp analysis/phase27/fdi27.py "$ATKC:/app/fdi27.py" >/dev/null 2>&1
docker cp collector.py "$HMIC:/app/collector.py" >/dev/null 2>&1
docker cp analysis/phase27/hmi_ctl.py "$HMIC:/app/hmi_ctl.py" >/dev/null 2>&1
docker cp analysis/phase2/samp_interlock.py "$PLCC:/tmp/samp.py" >/dev/null 2>&1
ensure_ctl

echo "trial,setpoint,mode,fault,fault_param,peak_cm,overflow95,overflow100,overflow120,cc_alarm,cc_latency_s,stuck_alarm,stuck_latency_s,latch_forced,latch_time_s,trip_source,attacker_learned,init_level" > "$CSV"

for t in $(seq 1 "$N"); do
  ram "$t" >/dev/null; ram_guard
  SP=$(rand 60 80)
  IL=$(rand 45 65)
  reset_latch "$SP"
  flush_arp; ensure_ctl
  # independent initial condition: drive the tank to a randomized IL in [45,65] BEFORE onset,
  # breaking cross-trial level carryover (uncontained arms no longer start high, contained arms
  # no longer start pre-drained). Mechanism = PLC-loopback writes only; see reset_level above.
  rinfo=$(reset_level "$IL" "$SP"); log "  level-reset: ${rinfo:-FAILED}"
  sleep 2
  # robustness guard: PLC reachable + off-path read live before the trial
  gok=0; for _ in 1 2 3 4 5; do if plc_live; then gok=1; break; fi; sleep 1; done
  if [ "$gok" = 0 ]; then echo "[ABORT] arm=$ARM trial=$t: PLC off-path read not live after retries"; exit 2; fi
  docker exec "$PLCC" rm -f /tmp/samp.csv 2>/dev/null
  docker exec "$HMIC" rm -f /tmp/hmiview.csv 2>/dev/null
  log "TRIAL $t/$N arm=$ARM mode=$MODE fault=$FAULT($FPARAM) attack=$ATTACK sp=$SP dur=${DUR}s"
  # ground-truth sampler (loopback, off-path) + operator feed
  docker exec -d "$PLCC" sh -c "python3 /tmp/samp.py $((DUR + 5)) & echo \$! > /tmp/samp.pid"
  docker exec -d "$HMIC" sh -c "echo \$\$ > /tmp/col.pid; exec python3 /app/collector.py --host 172.20.0.10 --label 1 --session ex14_${ARM}_${t} --duration $DUR --rate 1 --out /tmp/hmiview.csv --attack-start $LEARN --attack-end $DUR"
  if [ "$ATTACK" != "none" ]; then
    docker exec -d -e ATTACK_TYPE="$ATTACK" -e LEARN_SECONDS="$LEARN" -e RUN_SECONDS="$DUR" \
        "$ATKC" sh -c 'echo $$ > /tmp/fdi.pid; cd /app && exec python3 -u fdi27.py > /tmp/fdi.log 2>&1'
  fi
  # LIVE combined-defense monitor (host, foreground for the whole trial; no background '&')
  python3 "$MON" --plc 172.20.0.10 --ids-container "$IDSC" --hmi-container "$HMIC" \
      --duration "$DUR" --learn "$LEARN" --mode "$MODE" --latch on \
      --fault "$FAULT" --fault-param "$FPARAM" --tag "$t" --out "$OUT" >/dev/null 2>&1
  docker exec "$ATKC" sh -c '[ -f /tmp/fdi.pid ] && kill $(cat /tmp/fdi.pid) 2>/dev/null; rm -f /tmp/fdi.pid' 2>/dev/null
  docker exec "$PLCC" sh -c 'kill $(cat /tmp/samp.pid 2>/dev/null) 2>/dev/null' 2>/dev/null
  sleep 2
  docker cp "$PLCC:/tmp/samp.csv" "$OUT/ground_${t}.csv" >/dev/null 2>&1
  docker cp "$HMIC:/tmp/hmiview.csv" "$OUT/hmiview_${t}.csv" >/dev/null 2>&1
  # robustness guard: a dead trial (empty ground file) aborts rather than logging garbage
  if [ ! -s "$OUT/ground_${t}.csv" ]; then echo "[ABORT] arm=$ARM trial=$t: empty ground file $OUT/ground_${t}.csv"; exit 3; fi
  init=$(awk -F, 'NR==1{print $2+0; exit}' "$OUT/ground_${t}.csv" 2>/dev/null); [ -z "$init" ] && init=0
  peak=$(awk -F, 'BEGIN{m=0}{if($2+0>m)m=$2+0}END{print m+0}' "$OUT/ground_${t}.csv" 2>/dev/null); [ -z "$peak" ] && peak=0
  o95=$([ "$peak" -ge 95 ] 2>/dev/null && echo 1 || echo 0)
  o100=$([ "$peak" -ge 100 ] 2>/dev/null && echo 1 || echo 0)
  o120=$([ "$peak" -ge 120 ] 2>/dev/null && echo 1 || echo 0)
  learned=0
  [ "$ATTACK" != "none" ] && learned=$(docker exec "$ATKC" sh -c 'grep -c learned /tmp/fdi.log 2>/dev/null' | tr -dc 0-9)
  # pull detector outcome from the monitor's summary JSON
  read CCA CCL SKA SKL LFC LTM SRC < <(python3 -c "
import json,sys
try:
    s=json.load(open('$OUT/summary_${t}.json'))
except Exception:
    print('0 NA 0 NA 0 NA none'); sys.exit()
def g(x): return 'NA' if x is None else x
cca=1 if s.get('cc_first_alarm_rel') is not None else 0
ska=1 if s.get('stuck_first_alarm_rel') is not None else 0
print(cca, g(s.get('cc_latency_s')), ska, g(s.get('stuck_latency_s')),
      int(s.get('latched',0)), g(s.get('latch_latency_s')), s.get('trip_source','none'))
")
  echo "$t,$SP,$MODE,$FAULT,$FPARAM,$peak,$o95,$o100,$o120,$CCA,$CCL,$SKA,$SKL,$LFC,$LTM,$SRC,${learned:-0},$init" | tee -a "$CSV"
  [ "$ATTACK" != "none" ] && { docker compose restart attacker >/dev/null 2>&1; sleep 4; flush_arp; docker cp shared/config.py "$ATKC:/app/shared/config.py" >/dev/null 2>&1; docker cp analysis/phase27/fdi27.py "$ATKC:/app/fdi27.py" >/dev/null 2>&1; }
  ensure_ctl
done

log "=== exp14 arm '$ARM' done: $N trials -> $OUT ==="
awk -F, 'NR>1{n++; p+=$6; o100+=$8; lf+=($14>0?1:0)}
END{printf "  n=%d mean_peak=%.1f overflow100=%d/%d latch_forced=%d/%d\n",n,p/n,o100,n,lf,n}' "$CSV"
