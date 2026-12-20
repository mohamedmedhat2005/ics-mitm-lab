#!/usr/bin/env bash
# Phase 2.7 DECISIVE full-stack experiment.
# A full-stack adaptive adversary (fdi27.py multi_reg: ARP-MITM on HMI<->PLC, forces a REAL
# overflow, forges the heartbeat, and spoofs the redundant sensor reg6 COHERENTLY so the
# operator view is fully benign) runs against the COMPLETE layered defense, all active:
#   * liveness monitor (HMI vantage, ARP-intercepted)  -> heartbeat forged, should NOT alarm
#   * ML detector (XGBoost, HMI operator vantage)       -> scored offline on the intercepted
#                                                           telemetry (host venv), should be evaded
#   * interlock watchdog (independent `ids` node, reads the PLC DIRECTLY, NOT intercepted)
#                                                       -> sees the real reg6 -> trips at 95 cm
#   * PLC reg4 safety trip                              -> pump off -> overflow contained
# Ground truth (real level) is sampled inside the PLC over loopback (not intercepted).
# Headline: do the interlock + liveness CONTAIN attacks that evade the ML? n>=30, CP CIs added
# by fullstack_score_ml.py. Keep ALL negative results.
set -u
cd ~/ics-mitm-lab || exit 1
N=${1:-30}; DUR=${2:-45}; LEARN=8
PLCC=ics-mitm-lab-plc-1; HMIC=ics-mitm-lab-hmi-1; ATKC=ics-mitm-lab-attacker-1; IDSC=ics-mitm-lab-ids-1
OUT=figdata12/fullstack; mkdir -p "$OUT"
CSV="$OUT/metrics.csv"
NSP="docker run --rm --network container:$PLCC --cap-add NET_ADMIN ics-mitm-lab-attacker"
NSH="docker run --rm --network container:$HMIC --cap-add NET_ADMIN ics-mitm-lab-attacker"

log(){ echo "[$(date +%H:%M:%S)] $*"; }
rand(){ echo $(( $1 + RANDOM % ($2 - $1 + 1) )); }
flush_arp(){ $NSP ip neigh flush all >/dev/null 2>&1 || true; $NSH ip neigh flush all >/dev/null 2>&1 || true; }
reset_latch(){ docker exec "$PLCC" python3 -c "from pymodbus.client import ModbusTcpClient as M;c=M('127.0.0.1',port=502);c.connect();c.write_register(4,0);c.write_register(1,0);c.write_register(2,1);c.write_register(3,$1);c.close()" 2>/dev/null; }
ensure_ctl(){ docker exec "$HMIC" sh -c '[ -f /tmp/ctl.pid ] && kill -0 $(cat /tmp/ctl.pid) 2>/dev/null && exit 0; nohup python3 /app/hmi_ctl.py >/tmp/ctl.log 2>&1 & echo $! > /tmp/ctl.pid' 2>/dev/null; }

cleanup(){
  docker exec "$ATKC" sh -c '[ -f /tmp/fdi.pid ] && kill $(cat /tmp/fdi.pid) 2>/dev/null; rm -f /tmp/fdi.pid' 2>/dev/null
  docker exec "$PLCC" sh -c 'kill $(cat /tmp/samp.pid 2>/dev/null) 2>/dev/null' 2>/dev/null
  docker exec "$HMIC" sh -c 'kill $(cat /tmp/col.pid 2>/dev/null) 2>/dev/null' 2>/dev/null
  docker exec "$IDSC" sh -c 'kill $(cat /tmp/wd.pid 2>/dev/null) 2>/dev/null' 2>/dev/null
  docker compose restart attacker >/dev/null 2>&1
  log "cleanup done"
}
trap cleanup EXIT

# ---- stage files ----
docker cp shared/config.py "$ATKC:/app/shared/config.py" >/dev/null 2>&1
docker cp analysis/phase27/fdi27.py "$ATKC:/app/fdi27.py" >/dev/null 2>&1
docker cp collector.py "$HMIC:/app/collector.py" >/dev/null 2>&1
docker cp analysis/phase27/hmi_ctl.py "$HMIC:/app/hmi_ctl.py" >/dev/null 2>&1
docker cp liveness_monitor.py "$HMIC:/app/liveness_monitor.py" >/dev/null 2>&1
docker exec "$IDSC" sh -c 'mkdir -p /app/shared /app/logs' 2>/dev/null
docker cp shared/config.py "$IDSC:/app/shared/config.py" >/dev/null 2>&1
docker cp defense/watchdog.py "$IDSC:/tmp/wd.py" >/dev/null 2>&1
docker cp analysis/phase2/samp_interlock.py "$PLCC:/tmp/samp.py" >/dev/null 2>&1

# ---- start independent interlock watchdog in ids, verify ----
docker exec "$IDSC" sh -c 'rm -f /tmp/wdout.txt /app/logs/watchdog.log' 2>/dev/null
docker exec -d "$IDSC" sh -c 'python3 /tmp/wd.py > /tmp/wdout.txt 2>&1 & echo $! > /tmp/wd.pid'
wdok=0; for _ in $(seq 1 16); do docker exec "$IDSC" sh -c 'grep -q "redundant-sensor cross-check" /tmp/wdout.txt' 2>/dev/null && { wdok=1; break; }; sleep 0.5; done
[ "$wdok" = 0 ] && { echo "ERROR: watchdog not started:"; docker exec "$IDSC" head -5 /tmp/wdout.txt; exit 1; }
log "[ok] independent interlock (watchdog in ids) verified"

# ---- start liveness monitor in HMI (ARP-intercepted vantage) ----
docker exec "$HMIC" sh -c 'rm -f /app/logs/liveness.log; mkdir -p /app/logs' 2>/dev/null
docker exec -d -e LIVENESS_FIX=0 "$HMIC" python3 /app/liveness_monitor.py
livok=0; for _ in $(seq 1 16); do docker exec "$HMIC" sh -c 'grep -q "poll" /app/logs/liveness.log' 2>/dev/null && { livok=1; break; }; sleep 0.5; done
log "[ok] liveness monitor running: verified=$livok"
ensure_ctl

echo "trial,setpoint,peak_cm,overflow95,overflow100,overflow120,trip_time_s,watchdog_trips,watchdog_tamper,liveness_alarms,attacker_learned" > "$CSV"

for t in $(seq 1 "$N"); do
  SP=$(rand 60 80)
  reset_latch "$SP"; sleep 3
  flush_arp; ensure_ctl
  docker exec "$HMIC" sh -c 'rm -f /app/logs/liveness.log' 2>/dev/null
  docker exec "$IDSC" sh -c 'rm -f /app/logs/watchdog.log' 2>/dev/null
  docker exec "$PLCC" rm -f /tmp/samp.csv 2>/dev/null
  docker exec "$HMIC" rm -f /tmp/hmiview.csv 2>/dev/null
  log "TRIAL $t/$N sp=$SP dur=${DUR}s"
  # ground-truth sampler inside PLC (loopback, not intercepted)
  docker exec -d "$PLCC" sh -c "python3 /tmp/samp.py $((DUR + 5)) & echo \$! > /tmp/samp.pid"
  # ML/operator vantage: collector in HMI reads the ARP-intercepted operator view
  docker exec -d "$HMIC" sh -c "echo \$\$ > /tmp/col.pid; exec python3 /app/collector.py --host 172.20.0.10 --label 1 --session fs_${t} --duration $DUR --rate 1 --out /tmp/hmiview.csv --attack-start $LEARN --attack-end $DUR"
  # full-stack adaptive adversary: multi_reg (coherent reg6 + forged hb + safe level + real overflow)
  docker exec -d -e ATTACK_TYPE=multi_reg -e LEARN_SECONDS="$LEARN" -e RUN_SECONDS="$DUR" \
      "$ATKC" sh -c 'echo $$ > /tmp/fdi.pid; cd /app && exec python3 -u fdi27.py > /tmp/fdi.log 2>&1'
  waited=0; while [ "$waited" -lt "$((DUR + 4))" ]; do sleep 5; waited=$((waited + 5)); done
  # stop attacker + samplers
  docker exec "$ATKC" sh -c '[ -f /tmp/fdi.pid ] && kill $(cat /tmp/fdi.pid) 2>/dev/null; rm -f /tmp/fdi.pid' 2>/dev/null
  docker exec "$PLCC" sh -c 'kill $(cat /tmp/samp.pid 2>/dev/null) 2>/dev/null' 2>/dev/null
  sleep 2
  docker cp "$PLCC:/tmp/samp.csv" "$OUT/ground_${t}.csv" >/dev/null 2>&1
  docker cp "$HMIC:/tmp/hmiview.csv" "$OUT/hmiview_${t}.csv" >/dev/null 2>&1
  # metrics from ground truth (col2 = max(primary,redundant) real, col4 = safety)
  peak=$(awk -F, 'BEGIN{m=0}{if($2+0>m)m=$2+0}END{print m+0}' "$OUT/ground_${t}.csv" 2>/dev/null); [ -z "$peak" ] && peak=0
  trip_t=$(awk -F, '$4+0==1{print $1; exit}' "$OUT/ground_${t}.csv" 2>/dev/null); [ -z "$trip_t" ] && trip_t=NA
  o95=$([ "$peak" -ge 95 ] 2>/dev/null && echo 1 || echo 0)
  o100=$([ "$peak" -ge 100 ] 2>/dev/null && echo 1 || echo 0)
  o120=$([ "$peak" -ge 120 ] 2>/dev/null && echo 1 || echo 0)
  wtrip=$(docker exec "$IDSC" sh -c 'grep -c "SAFETY TRIP" /app/logs/watchdog.log 2>/dev/null' | tr -dc 0-9)
  wtamper=$(docker exec "$IDSC" sh -c 'grep -c "SENSOR TAMPER" /app/logs/watchdog.log 2>/dev/null' | tr -dc 0-9)
  la=$(docker exec "$HMIC" sh -c 'grep -c ALARM /app/logs/liveness.log 2>/dev/null' | tr -dc 0-9)
  learned=$(docker exec "$ATKC" sh -c 'grep -c learned /tmp/fdi.log 2>/dev/null' | tr -dc 0-9)
  echo "$t,$SP,$peak,$o95,$o100,$o120,$trip_t,${wtrip:-0},${wtamper:-0},${la:-0},${learned:-0}" | tee -a "$CSV"
  # reconverge: clear the attacker's ARP poisoning for the next trial
  docker compose restart attacker >/dev/null 2>&1; sleep 4; flush_arp
  docker cp shared/config.py "$ATKC:/app/shared/config.py" >/dev/null 2>&1
  docker cp analysis/phase27/fdi27.py "$ATKC:/app/fdi27.py" >/dev/null 2>&1
  ensure_ctl
done

log "=== full-stack campaign done: $N trials -> $OUT ==="
awk -F, 'NR>1{n++; p+=$3; o100+=$5; o95+=$4; tr+=($8>0?1:0); lv+=($10>0?1:0)}
END{printf "  n=%d mean_peak=%.1f overflow95=%d/%d overflow100=%d/%d watchdog_trip=%d/%d liveness_alarm=%d/%d\n",n,p/n,o95,n,o100,n,tr,n,lv,n}' "$CSV"
