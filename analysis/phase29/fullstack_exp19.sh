#!/usr/bin/env bash
# Phase 2.9 Experiment 19: environmental robustness sweep (reviewer item 19).
# Clone of fullstack_exp14.sh with three differences, nothing else:
#   * the plc runs from the plc:exp19 image (env-guarded physics shim) via the ADDITIVE override
#     docker-compose.exp19.yml; the arm's PLC_NOISE_CM / PUMP_RATE_CM / DRAIN_RATE_CM are exported
#     and the plc+ids are RE-CREATED (not just restarted) so the env takes effect.
#   * network delay is applied as netem on the OPERATOR (hmi) channel eth0 by a NET_ADMIN sidecar
#     sharing the hmi netns; cleared on exit. The off-path (ids) read path is NOT impaired.
#   * mode is always 'combined' and the monitor fault is always 'none' (clean off-path read: only
#     the ENVIRONMENT changes). metrics.csv gains noise,flow(pump),delay columns.
# Detector logic (combined_monitor.py), interlock, and watchdog.py are unchanged.
# Usage:
#   fullstack_exp19.sh <arm> <attack|none> <noise> <pump> <drain> <delay:none|30|100> [N=30] [DUR=45]
# Examples:
#   fullstack_exp19.sh nominal_attack  multi_reg 1 2 1 none       # regression gate (env defaults)
#   fullstack_exp19.sh noise3_attack   multi_reg 3 2 1 none
#   fullstack_exp19.sh flow3_attack    multi_reg 1 3 1 none
#   fullstack_exp19.sh delay100_attack multi_reg 1 2 1 100
set -u
cd ~/ics-mitm-lab || exit 1
ARM=${1:?arm name required}; ATTACK=${2:?attack type or 'none' required}
NOISE=${3:?noise amplitude required}; PUMP=${4:?pump rate required}; DRAIN=${5:?drain rate required}
DELAY=${6:?delay code none|30|100 required}
N=${7:-30}; DUR=${8:-45}; LEARN=8; MODE=combined; FAULT=none; FPARAM=0
PLCC=ics-mitm-lab-plc-1; HMIC=ics-mitm-lab-hmi-1; ATKC=ics-mitm-lab-attacker-1; IDSC=ics-mitm-lab-ids-1
OUT="figdata14/exp19_${ARM}"; mkdir -p "$OUT"
CSV="$OUT/metrics.csv"
RAMLOG="$OUT/ram.log"
MON="analysis/phase29/combined_monitor.py"
DC="docker compose -f docker-compose.yml -f docker-compose.exp19.yml"
NSP="docker run --rm --network container:$PLCC --cap-add NET_ADMIN ics-mitm-lab-attacker"
NSH="docker run --rm --network container:$HMIC --cap-add NET_ADMIN ics-mitm-lab-attacker"
export PLC_NOISE_CM="$NOISE" PUMP_RATE_CM="$PUMP" DRAIN_RATE_CM="$DRAIN"

log(){ echo "[$(date +%H:%M:%S)] $*"; }
rand(){ echo $(( $1 + RANDOM % ($2 - $1 + 1) )); }
flush_arp(){ $NSP ip neigh flush all >/dev/null 2>&1 || true; $NSH ip neigh flush all >/dev/null 2>&1 || true; }
# netem on the operator (hmi) channel eth0 via a NET_ADMIN sidecar in the hmi netns.
netem_spec(){ case "$DELAY" in 30) echo "delay 30ms 10ms loss 2%";; 100) echo "delay 100ms";; *) echo "";; esac; }
apply_netem(){ local s; s=$(netem_spec); [ -z "$s" ] && { log "  netem: none (nominal)"; return 0; }
  $NSH sh -c "tc qdisc replace dev eth0 root netem $s" >/dev/null 2>&1 \
    && log "  netem on hmi eth0: $s" || log "  netem FAILED to apply ($s)"; }
clear_netem(){ $NSH sh -c 'tc qdisc del dev eth0 root 2>/dev/null' >/dev/null 2>&1 || true; }
plc_live(){ python3 -c "from pymodbus.client import ModbusTcpClient as M;c=M('172.20.0.10',port=502,timeout=2);c.connect();r=c.read_holding_registers(0,count=7);c.close();import sys;sys.exit(0 if ((not r.isError()) and len(r.registers)>=7) else 1)" 2>/dev/null; }
reset_latch(){ docker exec "$PLCC" python3 -c "from pymodbus.client import ModbusTcpClient as M;c=M('127.0.0.1',port=502);c.connect();c.write_register(4,0);c.write_register(1,0);c.write_register(2,1);c.write_register(3,$1);c.close()" 2>/dev/null; }
# Independent initial condition (NO cross-trial carryover): drive true_level to a randomized L0
# via PLC-loopback pump/valve writes (operator held passive by a temp setpoint), then restore the
# trial setpoint. Identical mechanism to fullstack_exp14.sh; works at any swept pump/drain rate.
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
if cur > L0:                       # drain (operator passive: setpoint=0)
    c.write_register(3, 0)
    while lvl() > L0 and time.time() < deadline:
        c.write_register(1, 0); c.write_register(2, 1); time.sleep(0.5)
elif cur < L0:                     # fill (operator passive: setpoint=120)
    c.write_register(3, 120)
    while lvl() < L0 and time.time() < deadline:
        c.write_register(1, 1); c.write_register(2, 0); time.sleep(0.5)
c.write_register(1, 0); c.write_register(2, 0); c.write_register(4, 0); c.write_register(3, SP)
print("target=%d achieved=%d sp=%d prev_end=%d" % (L0, lvl(), SP, cur))
c.close()
PY
}
ensure_ctl(){ docker exec "$HMIC" sh -c '[ -f /tmp/ctl.pid ] && kill -0 $(cat /tmp/ctl.pid) 2>/dev/null && exit 0; nohup python3 /app/hmi_ctl.py >/tmp/ctl.log 2>&1 & echo $! > /tmp/ctl.pid' 2>/dev/null; }
ram(){ local a; a=$(free -m | awk '/^Mem:/{print $7}'); echo "[$(date +%H:%M:%S)] trial=$1 avail_mb=$a" >> "$RAMLOG"; echo "$a"; }
ram_guard(){ local tries=0 a; while :; do a=$(free -m | awk '/^Mem:/{print $7}'); [ "${a:-9999}" -ge 1500 ] && break; tries=$((tries+1)); [ "$tries" -ge 20 ] && { echo "[$(date +%H:%M:%S)] RAM low ($a MB) - continuing after 20 waits" >> "$RAMLOG"; break; }; echo "[$(date +%H:%M:%S)] RAM low ($a MB), pause 15s" >> "$RAMLOG"; sleep 15; done; }
# Per-trial |rho| max for independent residual verification. rho = x_r (off-path truth, ground col2)
# minus operator level (hmiview). Off-path cadence, merge_asof backward tol=1s -- NO look-ahead on
# x_o -- identical alignment to exp17_twosided.py. This only RECORDS a measurement from the raw
# files already saved; it touches no detector/interlock logic. Prints NA on any failure.
rho_abs_max(){  # $1=ground csv (headerless t_rel,x_r,...)  $2=hmiview csv (header; t_rel,level)
  python3 - "$1" "$2" <<'PY' 2>/dev/null
import sys
try:
    import pandas as pd
    g = pd.read_csv(sys.argv[1], header=None, usecols=[0, 1], names=["t_rel", "x_r"])
    d = pd.read_csv(sys.argv[2], usecols=["t_rel", "level"])
    g = g.dropna().sort_values("t_rel"); d = d.dropna().sort_values("t_rel")
    m = pd.merge_asof(g[["t_rel", "x_r"]], d[["t_rel", "level"]], on="t_rel",
                      direction="backward", tolerance=1.0).dropna()
    print("NA" if len(m) == 0 else "%.0f" % (m["x_r"] - m["level"]).abs().max())
except Exception:
    print("NA")
PY
}

cleanup(){
  clear_netem
  docker exec "$ATKC" sh -c '[ -f /tmp/fdi.pid ] && kill $(cat /tmp/fdi.pid) 2>/dev/null; rm -f /tmp/fdi.pid' 2>/dev/null
  docker exec "$PLCC" sh -c 'kill $(cat /tmp/samp.pid 2>/dev/null) 2>/dev/null' 2>/dev/null
  docker exec "$HMIC" sh -c 'kill $(cat /tmp/col.pid 2>/dev/null) 2>/dev/null' 2>/dev/null
  docker compose restart attacker >/dev/null 2>&1
  log "cleanup done (netem cleared)"
}
trap cleanup EXIT

# ---- clean slate for this arm: RE-CREATE plc+ids from plc:exp19 with this arm's env so the shim
#      picks up the sweep values. Reversible: the stock images and compose.yml are untouched. ----
log "exp19 arm '$ARM': noise=$NOISE pump=$PUMP drain=$DRAIN delay=$DELAY attack=$ATTACK"
log "recreating plc+ids from plc:exp19 (env applied)"
$DC up -d --force-recreate plc ids >/dev/null 2>&1
sleep 3
gok=0; for _ in $(seq 1 20); do if plc_live; then gok=1; break; fi; sleep 1; done
[ "$gok" = 0 ] && { echo "[ABORT] arm=$ARM: PLC not reachable after plc+ids recreate"; exit 2; }
apply_netem

# ---- stage files (NO watchdog.py: not the trip source here) ----
docker cp shared/config.py "$ATKC:/app/shared/config.py" >/dev/null 2>&1
docker cp analysis/phase27/fdi27.py "$ATKC:/app/fdi27.py" >/dev/null 2>&1
docker cp collector.py "$HMIC:/app/collector.py" >/dev/null 2>&1
docker cp analysis/phase27/hmi_ctl.py "$HMIC:/app/hmi_ctl.py" >/dev/null 2>&1
docker cp analysis/phase2/samp_interlock.py "$PLCC:/tmp/samp.py" >/dev/null 2>&1
ensure_ctl

echo "trial,setpoint,mode,fault,fault_param,peak_cm,overflow95,overflow100,overflow120,cc_alarm,cc_latency_s,stuck_alarm,stuck_latency_s,latch_forced,latch_time_s,trip_source,attacker_learned,init_level,noise,flow,delay,rho_abs_max" > "$CSV"

for t in $(seq 1 "$N"); do
  ram "$t" >/dev/null; ram_guard
  SP=$(rand 60 80)
  IL=$(rand 45 65)
  reset_latch "$SP"
  flush_arp; ensure_ctl
  rinfo=$(reset_level "$IL" "$SP"); log "  level-reset: ${rinfo:-FAILED}"
  sleep 2
  gok=0; for _ in 1 2 3 4 5; do if plc_live; then gok=1; break; fi; sleep 1; done
  if [ "$gok" = 0 ]; then echo "[ABORT] arm=$ARM trial=$t: PLC off-path read not live after retries"; exit 2; fi
  docker exec "$PLCC" rm -f /tmp/samp.csv 2>/dev/null
  docker exec "$HMIC" rm -f /tmp/hmiview.csv 2>/dev/null
  log "TRIAL $t/$N arm=$ARM noise=$NOISE pump=$PUMP drain=$DRAIN delay=$DELAY attack=$ATTACK sp=$SP dur=${DUR}s"
  docker exec -d "$PLCC" sh -c "python3 /tmp/samp.py $((DUR + 5)) & echo \$! > /tmp/samp.pid"
  docker exec -d "$HMIC" sh -c "echo \$\$ > /tmp/col.pid; exec python3 /app/collector.py --host 172.20.0.10 --label 1 --session ex19_${ARM}_${t} --duration $DUR --rate 1 --out /tmp/hmiview.csv --attack-start $LEARN --attack-end $DUR"
  if [ "$ATTACK" != "none" ]; then
    docker exec -d -e ATTACK_TYPE="$ATTACK" -e LEARN_SECONDS="$LEARN" -e RUN_SECONDS="$DUR" \
        "$ATKC" sh -c 'echo $$ > /tmp/fdi.pid; cd /app && exec python3 -u fdi27.py > /tmp/fdi.log 2>&1'
  fi
  python3 "$MON" --plc 172.20.0.10 --ids-container "$IDSC" --hmi-container "$HMIC" \
      --duration "$DUR" --learn "$LEARN" --mode "$MODE" --latch on \
      --fault "$FAULT" --fault-param "$FPARAM" --tag "$t" --out "$OUT" >/dev/null 2>&1
  docker exec "$ATKC" sh -c '[ -f /tmp/fdi.pid ] && kill $(cat /tmp/fdi.pid) 2>/dev/null; rm -f /tmp/fdi.pid' 2>/dev/null
  docker exec "$PLCC" sh -c 'kill $(cat /tmp/samp.pid 2>/dev/null) 2>/dev/null' 2>/dev/null
  sleep 2
  docker cp "$PLCC:/tmp/samp.csv" "$OUT/ground_${t}.csv" >/dev/null 2>&1
  docker cp "$HMIC:/tmp/hmiview.csv" "$OUT/hmiview_${t}.csv" >/dev/null 2>&1
  if [ ! -s "$OUT/ground_${t}.csv" ]; then echo "[ABORT] arm=$ARM trial=$t: empty ground file $OUT/ground_${t}.csv"; exit 3; fi
  RHOMAX=$(rho_abs_max "$OUT/ground_${t}.csv" "$OUT/hmiview_${t}.csv"); [ -z "$RHOMAX" ] && RHOMAX=NA
  init=$(awk -F, 'NR==1{print $2+0; exit}' "$OUT/ground_${t}.csv" 2>/dev/null); [ -z "$init" ] && init=0
  peak=$(awk -F, 'BEGIN{m=0}{if($2+0>m)m=$2+0}END{print m+0}' "$OUT/ground_${t}.csv" 2>/dev/null); [ -z "$peak" ] && peak=0
  o95=$([ "$peak" -ge 95 ] 2>/dev/null && echo 1 || echo 0)
  o100=$([ "$peak" -ge 100 ] 2>/dev/null && echo 1 || echo 0)
  o120=$([ "$peak" -ge 120 ] 2>/dev/null && echo 1 || echo 0)
  learned=0
  [ "$ATTACK" != "none" ] && learned=$(docker exec "$ATKC" sh -c 'grep -c learned /tmp/fdi.log 2>/dev/null' | tr -dc 0-9)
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
  echo "$t,$SP,$MODE,$FAULT,$FPARAM,$peak,$o95,$o100,$o120,$CCA,$CCL,$SKA,$SKL,$LFC,$LTM,$SRC,${learned:-0},$init,$NOISE,$PUMP,$DELAY,$RHOMAX" | tee -a "$CSV"
  [ "$ATTACK" != "none" ] && { docker compose restart attacker >/dev/null 2>&1; sleep 4; flush_arp; docker cp shared/config.py "$ATKC:/app/shared/config.py" >/dev/null 2>&1; docker cp analysis/phase27/fdi27.py "$ATKC:/app/fdi27.py" >/dev/null 2>&1; }
  ensure_ctl
done

log "=== exp19 arm '$ARM' done: $N trials -> $OUT ==="
awk -F, 'NR>1{n++; p+=$6; o100+=$8; lf+=($14>0?1:0); cc+=($10>0?1:0)}
END{printf "  n=%d mean_peak=%.1f overflow100=%d/%d latch_forced=%d/%d cc_alarm=%d/%d\n",n,p/n,o100,n,lf,n,cc,n}' "$CSV"
