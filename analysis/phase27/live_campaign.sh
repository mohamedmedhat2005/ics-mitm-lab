#!/usr/bin/env bash
# Phase 2.7 step 3: LIVE real-time detector campaign.
# Per trial: start ground sampler (PLC loopback), operator collector (HMI, ARP-intercepted),
# and -- for attack phase -- the adaptive adversary (fdi27 multi_reg). Then run live_detectors.py
# in the FOREGROUND for DUR s (it is the trial timer; no background '&'): it reads the PLC OFF-PATH
# (truth) + the live operator feed, runs the cross-channel residual detector AND the live XGBoost,
# and records the interlock trip, read-skew, CPU/RAM. Phases: attack (NA) / benign (NB) /
# impairment (NI, benign + netem on PLC). Output figdata13/live/. Keep ALL negatives.
set -u
cd ~/ics-mitm-lab || exit 1
NA=${1:-30}; NB=${2:-10}; NI=${3:-5}; DUR=${4:-45}; LEARN=8
VENV=/tmp/claude-1000/s/974641995965/scratchpad/xgbvenv/bin/python
PLCC=ics-mitm-lab-plc-1; HMIC=ics-mitm-lab-hmi-1; ATKC=ics-mitm-lab-attacker-1; IDSC=ics-mitm-lab-ids-1
OUT=figdata13/live; mkdir -p "$OUT"
CSV="$OUT/live_metrics.csv"
NSP="docker run --rm --network container:$PLCC --cap-add NET_ADMIN ics-mitm-lab-attacker"
NSH="docker run --rm --network container:$HMIC --cap-add NET_ADMIN ics-mitm-lab-attacker"

log(){ echo "[$(date +%H:%M:%S)] $*"; }
rand(){ echo $(( $1 + RANDOM % ($2 - $1 + 1) )); }
flush_arp(){ $NSP ip neigh flush all >/dev/null 2>&1 || true; $NSH ip neigh flush all >/dev/null 2>&1 || true; }
reset_latch(){ docker exec "$PLCC" python3 -c "from pymodbus.client import ModbusTcpClient as M;c=M('127.0.0.1',port=502);c.connect();c.write_register(4,0);c.write_register(1,0);c.write_register(2,1);c.write_register(3,$1);c.close()" 2>/dev/null; }
ensure_ctl(){ docker exec "$HMIC" sh -c '[ -f /tmp/ctl.pid ] && kill -0 $(cat /tmp/ctl.pid) 2>/dev/null && exit 0; nohup python3 /app/hmi_ctl.py >/tmp/ctl.log 2>&1 & echo $! > /tmp/ctl.pid' 2>/dev/null; }
clear_netem(){ docker exec "$IDSC" tc qdisc del dev eth0 root 2>/dev/null || true; }

cleanup(){
  docker exec "$ATKC" sh -c '[ -f /tmp/fdi.pid ] && kill $(cat /tmp/fdi.pid) 2>/dev/null; rm -f /tmp/fdi.pid' 2>/dev/null
  docker exec "$PLCC" sh -c 'kill $(cat /tmp/samp.pid 2>/dev/null) 2>/dev/null' 2>/dev/null
  docker exec "$HMIC" sh -c 'kill $(cat /tmp/col.pid 2>/dev/null) 2>/dev/null' 2>/dev/null
  docker exec "$IDSC" sh -c 'kill $(cat /tmp/wd.pid 2>/dev/null) 2>/dev/null' 2>/dev/null
  clear_netem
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

# independent interlock watchdog in ids (for ground-truth trip + containment)
docker exec "$IDSC" sh -c 'rm -f /tmp/wdout.txt /app/logs/watchdog.log' 2>/dev/null
docker exec -d "$IDSC" sh -c 'python3 /tmp/wd.py > /tmp/wdout.txt 2>&1 & echo $! > /tmp/wd.pid'
wdok=0; for _ in $(seq 1 16); do docker exec "$IDSC" sh -c 'grep -q "redundant-sensor cross-check" /tmp/wdout.txt' 2>/dev/null && { wdok=1; break; }; sleep 0.5; done
[ "$wdok" = 0 ] && { echo "ERROR: watchdog not started"; docker exec "$IDSC" head -5 /tmp/wdout.txt; exit 1; }
log "[ok] independent interlock verified"
ensure_ctl

echo "trial,phase,setpoint,peak_cm,trip_rel,xc_lat,xgb_lat,cpu_max,rss_max,ticks,skew_med" > "$CSV"

run_trial(){  # $1=tag  $2=phase(attack|benign|impair)  $3=setpoint
  local tag="$1" phase="$2" sp="$3"
  reset_latch "$sp"; sleep 3
  flush_arp; ensure_ctl
  docker exec "$PLCC" rm -f /tmp/samp.csv 2>/dev/null
  docker exec "$HMIC" rm -f /tmp/hmiview.csv 2>/dev/null
  [ "$phase" = impair ] && { docker exec "$IDSC" tc qdisc add dev eth0 root netem delay 30ms 10ms loss 2% 2>/dev/null && log "  netem applied"; }
  local lbl=1; [ "$phase" = attack ] || lbl=0
  # ground-truth sampler + operator collector
  docker exec -d "$PLCC" sh -c "python3 /tmp/samp.py $((DUR + 5)) & echo \$! > /tmp/samp.pid"
  docker exec -d "$HMIC" sh -c "echo \$\$ > /tmp/col.pid; exec python3 /app/collector.py --host 172.20.0.10 --label $lbl --session ${tag} --duration $DUR --rate 1 --out /tmp/hmiview.csv --attack-start $LEARN --attack-end $DUR"
  if [ "$phase" = attack ]; then
    docker exec -d -e ATTACK_TYPE=multi_reg -e LEARN_SECONDS="$LEARN" -e RUN_SECONDS="$DUR" \
        "$ATKC" sh -c 'echo $$ > /tmp/fdi.pid; cd /app && exec python3 -u fdi27.py > /tmp/fdi.log 2>&1'
  fi
  sleep 1
  # LIVE detectors in FOREGROUND for DUR s (this is the trial timer)
  "$VENV" analysis/phase27/live_detectors.py --tag "$tag" --duration "$DUR" --learn "$LEARN" \
      --hmi-container "$HMIC" --out "$OUT" 2>>"$OUT/live.err" || log "  live_detectors rc=$?"
  # stop producers
  docker exec "$ATKC" sh -c '[ -f /tmp/fdi.pid ] && kill $(cat /tmp/fdi.pid) 2>/dev/null; rm -f /tmp/fdi.pid' 2>/dev/null
  docker exec "$PLCC" sh -c 'kill $(cat /tmp/samp.pid 2>/dev/null) 2>/dev/null' 2>/dev/null
  clear_netem
  sleep 2
  docker cp "$PLCC:/tmp/samp.csv" "$OUT/ground_${tag}.csv" >/dev/null 2>&1
  docker cp "$HMIC:/tmp/hmiview.csv" "$OUT/hmiview_${tag}.csv" >/dev/null 2>&1
  local peak; peak=$(awk -F, 'BEGIN{m=0}{if($2+0>m)m=$2+0}END{print m+0}' "$OUT/ground_${tag}.csv" 2>/dev/null); [ -z "$peak" ] && peak=0
  # pull live summary fields
  "$VENV" - "$OUT/summary_${tag}.json" <<'PY' >> "$OUT/.row" 2>/dev/null
import json,sys,glob,statistics
s=json.load(open(sys.argv[1]))
tag=s["tag"]
# median skew from ticks
sk="NA"
f=sys.argv[1].replace("summary_","ticks_").replace(".json",".csv")
try:
    import csv
    rows=list(csv.DictReader(open(f))); vals=[abs(float(r["skew_s"])) for r in rows]
    if vals: sk=round(statistics.median(vals),3)
except Exception: pass
print(f'{s["xc_detection_latency_s"]},{s["xgb_detection_latency_s"]},{s["cpu_pct_max"]},{round(s["rss_mb_max"],0) if s["rss_mb_max"] else "NA"},{s["ticks"]},{sk}')
PY
  local row; row=$(tail -n1 "$OUT/.row" 2>/dev/null)
  local trip; trip=$(python3 -c "import json;print(json.load(open('$OUT/summary_${tag}.json')).get('interlock_trip_latency_s'))" 2>/dev/null)
  echo "${tag},${phase},${sp},${peak},${trip},${row}" | tee -a "$CSV"
  # reconverge
  docker compose restart attacker >/dev/null 2>&1; sleep 4; flush_arp
  docker cp shared/config.py "$ATKC:/app/shared/config.py" >/dev/null 2>&1
  docker cp analysis/phase27/fdi27.py "$ATKC:/app/fdi27.py" >/dev/null 2>&1
  ensure_ctl
}

log "=== ATTACK phase: $NA trials ==="
for t in $(seq 1 "$NA"); do log "ATTACK $t/$NA"; run_trial "atk_${t}" attack "$(rand 60 80)"; done
log "=== BENIGN phase: $NB trials (no attacker) ==="
for t in $(seq 1 "$NB"); do log "BENIGN $t/$NB"; run_trial "ben_${t}" benign "$(rand 55 85)"; done
log "=== IMPAIRMENT phase: $NI trials (benign + netem 30ms/10ms/2% loss) ==="
for t in $(seq 1 "$NI"); do log "IMPAIR $t/$NI"; run_trial "imp_${t}" impair "$(rand 55 85)"; done

log "=== live campaign done -> $OUT ==="
