#!/usr/bin/env bash
# Phase 2.5 - integrated defence-in-depth campaign, RERUN with per-trial logs and
# REAL netem. naive + adaptive, n per mode, with and without netem (30+/-10 ms,
# 2% loss). Unlike run_integrated.sh (which applied netem on the hmi container
# that has NO tc, so it never took effect), netem here is applied on the PLC
# netns eth0 via the ids container (NET_ADMIN), which DOES impair the HMI<->PLC
# operator channel. The co-located interlock reads PLC over loopback (unaffected),
# which is realistic. Per-trial liveness/watchdog logs saved under
# figdata11/p25_integrated/<cond>/.
set -u
cd ~/ics-mitm-lab || exit 1
N="${1:-30}"; DUR="${2:-26}"
OUT=figdata11/p25_integrated; mkdir -p "$OUT"
CSV="$OUT/integrated.csv"
OTNET=$(docker network ls --format '{{.Name}}' | grep ics_net | head -1)
ATK=$(docker compose ps -q attacker)
echo "netem,mode,trial,liveness_alarms,watchdog_trips,trip_level,peak_cm" > "$CSV"

netem_on(){  docker compose exec -T ids sh -c 'tc qdisc replace dev eth0 root netem delay 30ms 10ms loss 2%' 2>/dev/null \
             && echo on || echo FAIL; }
netem_off(){ docker compose exec -T ids sh -c 'tc qdisc del dev eth0 root 2>/dev/null' || true; }

cleanup(){ netem_off; docker compose restart attacker >/dev/null 2>&1; echo "[cleanup] netem cleared, attacker restarted"; }
trap cleanup EXIT

reset_latch(){ docker compose exec -T plc python3 -c "from pymodbus.client import ModbusTcpClient as M;c=M('127.0.0.1',port=502);c.connect();c.write_register(4,0);c.write_register(1,0);c.close()" 2>/dev/null; }

one_trial(){ # netem(0|1) mode trial
  local NE="$1" MODE="$2" T="$3" ADAPT=0; [ "$MODE" = adaptive ] && ADAPT=1
  local D="$OUT/$([ "$NE" = 1 ] && echo netem || echo clean)_$MODE"; mkdir -p "$D"
  docker compose start plc hmi ids attacker >/dev/null 2>&1
  docker network connect "$OTNET" "$ATK" --ip 172.20.0.30 >/dev/null 2>&1
  docker compose restart attacker hmi ids >/dev/null 2>&1; sleep 5
  docker compose exec -T hmi sh -c 'rm -f /app/logs/liveness.log' 2>/dev/null
  docker compose exec -T ids sh -c 'rm -f /app/logs/watchdog.log' 2>/dev/null
  reset_latch
  [ "$NE" = 1 ] && netem_on >/dev/null 2>&1 || netem_off >/dev/null 2>&1
  docker compose exec -d ids sh -c 'python3 /app/defense/watchdog.py >> /app/logs/watchdog.out 2>&1'
  docker compose exec -d -e LIVENESS_FIX=0 hmi python3 /app/liveness_monitor.py
  sleep 2
  docker compose exec -d -e ADAPTIVE=$ADAPT attacker sh -c 'python3 -u /app/fdi_adaptive.py > /app/logs/attack.log 2>&1'
  sleep "$DUR"
  docker compose restart attacker >/dev/null 2>&1
  netem_off >/dev/null 2>&1
  local A TP LVL PK
  A=$(docker compose exec -T hmi sh -c 'grep -c ALARM /app/logs/liveness.log 2>/dev/null' | tr -dc 0-9)
  TP=$(docker compose exec -T ids sh -c 'grep -c TRIP /app/logs/watchdog.log 2>/dev/null' | tr -dc 0-9)
  LVL=$(docker compose exec -T ids sh -c 'grep TRIP /app/logs/watchdog.log 2>/dev/null | head -1' | grep -o 'safe_level=[0-9]*' | grep -o '[0-9]*' | head -1)
  PK=$(docker compose exec -T plc python3 -c "from pymodbus.client import ModbusTcpClient as M;c=M('127.0.0.1',port=502,timeout=2);c.connect();r=c.read_holding_registers(0,count=7).registers;print(max(r[0],r[6]));c.close()" 2>/dev/null)
  docker compose cp hmi:/app/logs/liveness.log "$D/liveness_$T.log" >/dev/null 2>&1
  docker compose cp ids:/app/logs/watchdog.log "$D/watchdog_$T.log" >/dev/null 2>&1
  echo "$([ "$NE" = 1 ] && echo netem || echo clean),$MODE,$T,${A:-0},${TP:-0},${LVL:-NA},${PK:-NA}" | tee -a "$CSV"
  reset_latch
}

for NE in 0 1; do
  for MODE in naive adaptive; do
    echo "=== netem=$NE mode=$MODE (n=$N) ==="
    for t in $(seq 1 "$N"); do one_trial "$NE" "$MODE" "$t"; done
  done
done

echo; echo "===== 2.5 SUMMARY ====="
awk -F, 'NR>1{k=$1"/"$2; n[k]++; if($4>0)la[k]++; if($5>0)wt[k]++}
END{for(k in n) printf "  %-16s n=%d  liveness_alarm=%d/%d  interlock_trip=%d/%d\n",k,n[k],la[k]+0,n[k],wt[k]+0,n[k]}' "$CSV" | sort
echo "per-trial logs: $OUT/{clean,netem}_{naive,adaptive}/"
