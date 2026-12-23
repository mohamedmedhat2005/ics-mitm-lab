#!/usr/bin/env bash
# Phase 2.9 H1-closure experiment: fork of fullstack_n100_profile.sh with ONE functional
# change (PLC-side INTERLOCK_FAILSAFE enabled via docker-compose.yml env var, set up by the
# caller BEFORE running this script -- this script does not touch docker-compose.yml itself)
# and two harness changes: (1) watchdog.log is retained across trials instead of deleted
# every trial (per-trial counts computed via line-offset tracking), and (2) per-trial CPU%
# for all 4 containers is logged alongside avail_mb. Writes to figdata14/n100_<type>_failsafe/,
# never touches figdata13/ or the original figdata14/n100_<type>/.
# Usage: fullstack_n100_failsafe.sh <attack_type> [N=100] [DUR=45]
set -u
cd ~/ics-mitm-lab || exit 1
ATTACK_TYPE=${1:?attack type required}; N=${2:-100}; DUR=${3:-45}; LEARN=8
PLCC=ics-mitm-lab-plc-1; HMIC=ics-mitm-lab-hmi-1; ATKC=ics-mitm-lab-attacker-1; IDSC=ics-mitm-lab-ids-1
OUT="figdata14/n100_${ATTACK_TYPE}_failsafe"; mkdir -p "$OUT"
CSV="$OUT/metrics.csv"
RAMLOG="$OUT/ram.log"
CPULOG="$OUT/cpu.log"
NSP="docker run --rm --network container:$PLCC --cap-add NET_ADMIN ics-mitm-lab-attacker"
NSH="docker run --rm --network container:$HMIC --cap-add NET_ADMIN ics-mitm-lab-attacker"

log(){ echo "[$(date +%H:%M:%S)] $*"; }
rand(){ echo $(( $1 + RANDOM % ($2 - $1 + 1) )); }
flush_arp(){ $NSP ip neigh flush all >/dev/null 2>&1 || true; $NSH ip neigh flush all >/dev/null 2>&1 || true; }
reset_latch(){ docker exec "$PLCC" python3 -c "from pymodbus.client import ModbusTcpClient as M;c=M('127.0.0.1',port=502);c.connect();c.write_register(4,0);c.write_register(1,0);c.write_register(2,1);c.write_register(3,$1);c.close()" 2>/dev/null; }
ensure_ctl(){ docker exec "$HMIC" sh -c '[ -f /tmp/ctl.pid ] && kill -0 $(cat /tmp/ctl.pid) 2>/dev/null && exit 0; nohup python3 /app/hmi_ctl.py >/tmp/ctl.log 2>&1 & echo $! > /tmp/ctl.pid' 2>/dev/null; }
ram(){ local a; a=$(free -m | awk '/^Mem:/{print $7}'); echo "[$(date +%H:%M:%S)] trial=$1 avail_mb=$a" >> "$RAMLOG"; echo "$a"; }
ram_guard(){ local tries=0 a; while :; do a=$(free -m | awk '/^Mem:/{print $7}'); [ "${a:-9999}" -ge 1500 ] && break; tries=$((tries+1)); [ "$tries" -ge 20 ] && { echo "[$(date +%H:%M:%S)] RAM low ($a MB) - continuing after 20 waits" >> "$RAMLOG"; break; }; echo "[$(date +%H:%M:%S)] RAM low ($a MB), pause 15s" >> "$RAMLOG"; sleep 15; done; }
cpu_snap(){
  local t="$1"
  docker stats --no-stream --format '{{.Name}} {{.CPUPerc}}' "$PLCC" "$HMIC" "$IDSC" "$ATKC" 2>/dev/null \
    | awk -v t="$t" -v ts="$(date +%H:%M:%S)" '{printf "[%s] trial=%s %s %s\n", ts, t, $1, $2}' >> "$CPULOG"
}

cleanup(){
  docker exec "$ATKC" sh -c '[ -f /tmp/fdi.pid ] && kill $(cat /tmp/fdi.pid) 2>/dev/null; rm -f /tmp/fdi.pid' 2>/dev/null
  docker exec "$PLCC" sh -c 'kill $(cat /tmp/samp.pid 2>/dev/null) 2>/dev/null' 2>/dev/null
  docker exec "$HMIC" sh -c 'kill $(cat /tmp/col.pid 2>/dev/null) 2>/dev/null' 2>/dev/null
  docker cp "$IDSC:/app/logs/watchdog.log" "$OUT/watchdog_full.log" >/dev/null 2>&1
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

docker exec "$IDSC" sh -c 'rm -f /tmp/wdout.txt /app/logs/watchdog.log' 2>/dev/null
docker exec -d "$IDSC" sh -c 'python3 /tmp/wd.py > /tmp/wdout.txt 2>&1 & echo $! > /tmp/wd.pid'
wdok=0; for _ in $(seq 1 16); do docker exec "$IDSC" sh -c 'grep -q "redundant-sensor cross-check" /tmp/wdout.txt' 2>/dev/null && { wdok=1; break; }; sleep 0.5; done
[ "$wdok" = 0 ] && { echo "ERROR: watchdog not started"; docker exec "$IDSC" head -5 /tmp/wdout.txt; exit 1; }
log "[ok] independent interlock verified (INTERLOCK_FAILSAFE=$(docker exec "$PLCC" sh -c 'echo $INTERLOCK_FAILSAFE'))"
docker exec "$HMIC" sh -c 'rm -f /app/logs/liveness.log; mkdir -p /app/logs' 2>/dev/null
docker exec -d -e LIVENESS_FIX=0 "$HMIC" python3 /app/liveness_monitor.py
livok=0; for _ in $(seq 1 16); do docker exec "$HMIC" sh -c 'grep -q "poll" /app/logs/liveness.log' 2>/dev/null && { livok=1; break; }; sleep 0.5; done
log "[ok] liveness monitor running: verified=$livok"
ensure_ctl

echo "trial,setpoint,peak_cm,overflow95,overflow100,overflow120,trip_time_s,watchdog_trips,watchdog_tamper,liveness_alarms,attacker_learned" > "$CSV"

for t in $(seq 1 "$N"); do
  ram "$t" >/dev/null; ram_guard
  cpu_snap "$t"
  SP=$(rand 60 80)
  reset_latch "$SP"; sleep 3
  flush_arp; ensure_ctl
  docker exec "$HMIC" sh -c 'rm -f /app/logs/liveness.log' 2>/dev/null
  wd_offset=$(docker exec "$IDSC" sh -c 'wc -l < /app/logs/watchdog.log 2>/dev/null' | tr -dc 0-9); wd_offset=${wd_offset:-0}
  docker exec "$PLCC" rm -f /tmp/samp.csv 2>/dev/null
  docker exec "$HMIC" rm -f /tmp/hmiview.csv 2>/dev/null
  log "TRIAL $t/$N sp=$SP dur=${DUR}s (watchdog.log offset=$wd_offset)"
  docker exec -d "$PLCC" sh -c "python3 /tmp/samp.py $((DUR + 5)) & echo \$! > /tmp/samp.pid"
  docker exec -d "$HMIC" sh -c "echo \$\$ > /tmp/col.pid; exec python3 /app/collector.py --host 172.20.0.10 --label 1 --session fs_${ATTACK_TYPE}_failsafe_${t} --duration $DUR --rate 1 --out /tmp/hmiview.csv --attack-start $LEARN --attack-end $DUR"
  docker exec -d -e ATTACK_TYPE="$ATTACK_TYPE" -e LEARN_SECONDS="$LEARN" -e RUN_SECONDS="$DUR" \
      "$ATKC" sh -c 'echo $$ > /tmp/fdi.pid; cd /app && exec python3 -u fdi27.py > /tmp/fdi.log 2>&1'
  waited=0; while [ "$waited" -lt "$((DUR + 4))" ]; do sleep 5; waited=$((waited + 5)); done
  docker exec "$ATKC" sh -c '[ -f /tmp/fdi.pid ] && kill $(cat /tmp/fdi.pid) 2>/dev/null; rm -f /tmp/fdi.pid' 2>/dev/null
  docker exec "$PLCC" sh -c 'kill $(cat /tmp/samp.pid 2>/dev/null) 2>/dev/null' 2>/dev/null
  sleep 2
  cpu_snap "${t}_posttrial"
  docker cp "$PLCC:/tmp/samp.csv" "$OUT/ground_${t}.csv" >/dev/null 2>&1
  docker cp "$HMIC:/tmp/hmiview.csv" "$OUT/hmiview_${t}.csv" >/dev/null 2>&1
  docker cp "$IDSC:/app/logs/watchdog.log" "/tmp/wd_snapshot_${t}.log" >/dev/null 2>&1
  peak=$(awk -F, 'BEGIN{m=0}{if($2+0>m)m=$2+0}END{print m+0}' "$OUT/ground_${t}.csv" 2>/dev/null); [ -z "$peak" ] && peak=0
  trip_t=$(awk -F, '$4+0==1{print $1; exit}' "$OUT/ground_${t}.csv" 2>/dev/null); [ -z "$trip_t" ] && trip_t=NA
  o95=$([ "$peak" -ge 95 ] 2>/dev/null && echo 1 || echo 0)
  o100=$([ "$peak" -ge 100 ] 2>/dev/null && echo 1 || echo 0)
  o120=$([ "$peak" -ge 120 ] 2>/dev/null && echo 1 || echo 0)
  wtrip=$(tail -n "+$((wd_offset + 1))" "/tmp/wd_snapshot_${t}.log" 2>/dev/null | grep -c "SAFETY TRIP"); wtrip=${wtrip:-0}
  wtamper=$(tail -n "+$((wd_offset + 1))" "/tmp/wd_snapshot_${t}.log" 2>/dev/null | grep -c "SENSOR TAMPER"); wtamper=${wtamper:-0}
  la=$(docker exec "$HMIC" sh -c 'grep -c ALARM /app/logs/liveness.log 2>/dev/null' | tr -dc 0-9)
  learned=$(docker exec "$ATKC" sh -c 'grep -c learned /tmp/fdi.log 2>/dev/null' | tr -dc 0-9)
  echo "$t,$SP,$peak,$o95,$o100,$o120,$trip_t,${wtrip:-0},${wtamper:-0},${la:-0},${learned:-0}" | tee -a "$CSV"
  rm -f "/tmp/wd_snapshot_${t}.log"
  docker compose restart attacker >/dev/null 2>&1; sleep 4; flush_arp
  docker cp shared/config.py "$ATKC:/app/shared/config.py" >/dev/null 2>&1
  docker cp analysis/phase27/fdi27.py "$ATKC:/app/fdi27.py" >/dev/null 2>&1
  ensure_ctl
done

log "=== n100 full-stack FAILSAFE campaign done: $N trials -> $OUT ==="
awk -F, 'NR>1{n++; p+=$3; o100+=$5; tr+=($8>0?1:0); lv+=($10>0?1:0)}
END{printf "  n=%d mean_peak=%.1f overflow100=%d/%d watchdog_trip=%d/%d liveness_alarm=%d/%d\n",n,p/n,o100,n,tr,n,lv,n}' "$CSV"
