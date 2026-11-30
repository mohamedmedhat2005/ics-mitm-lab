#!/usr/bin/env bash
# Usage: bash run_repeat.sh [N] [dur]   -> repeats naive & adaptive N times each
set -u
N="${1:-15}"; DUR="${2:-28}"
cd ~/ics-mitm-lab
OTNET=$(docker network ls --format '{{.Name}}' | grep ics_net | head -1)
ATK=$(docker compose ps -q attacker)
CSV=~/ics-mitm-lab/results_fdi.csv
echo "mode,trial,liveness_alarms,watchdog_trips,trip_level,alarm_stall_s" > "$CSV"

one_trial () {
  local MODE="$1" TRIAL="$2" ADAPT=0
  [ "$MODE" = adaptive ] && ADAPT=1
  docker compose start plc hmi ids attacker >/dev/null 2>&1
  docker network connect "$OTNET" "$ATK" --ip 172.20.0.30 >/dev/null 2>&1
  docker compose restart attacker hmi ids >/dev/null 2>&1
  docker compose exec -T hmi sh -c 'rm -f /app/logs/liveness.log'
  docker compose exec -T ids sh -c 'rm -f /app/logs/watchdog.log'
  docker compose exec -T plc python3 -c "from pymodbus.client import ModbusTcpClient as M; c=M('127.0.0.1',port=502); c.connect(); c.write_register(4,0)" 2>/dev/null
  sleep 6
  docker compose exec -d ids sh -c 'python3 /app/defense/watchdog.py >> /app/logs/watchdog.out 2>&1'
  docker compose exec -d hmi python3 /app/liveness_monitor.py
  sleep 2
  docker compose exec -d -e ADAPTIVE=$ADAPT attacker sh -c 'python3 /app/fdi_adaptive.py > /app/logs/attack.log 2>&1'
  sleep "$DUR"
  docker compose restart attacker >/dev/null 2>&1
  local A T LVL LAT
  A=$(docker compose exec -T hmi sh -c 'grep -c ALARM /app/logs/liveness.log 2>/dev/null' | tr -dc 0-9)
  T=$(docker compose exec -T ids sh -c 'grep -c TRIP /app/logs/watchdog.log 2>/dev/null' | tr -dc 0-9)
  LVL=$(docker compose exec -T ids sh -c 'grep TRIP /app/logs/watchdog.log 2>/dev/null | head -1' | grep -o 'level [0-9]*' | grep -o '[0-9]*' | head -1)
  LAT=$(docker compose exec -T hmi sh -c 'grep ALARM /app/logs/liveness.log 2>/dev/null | head -1' | grep -o 'for [0-9.]*s' | grep -o '[0-9.]*')
  echo "$MODE,$TRIAL,${A:-0},${T:-0},${LVL:-NA},${LAT:-NA}" | tee -a "$CSV"
}

for i in $(seq 1 "$N"); do echo "[naive $i/$N]";    one_trial naive    "$i"; done
for i in $(seq 1 "$N"); do echo "[adaptive $i/$N]"; one_trial adaptive "$i"; done

echo; echo "===== SUMMARY (n=$N each) ====="
awk -F, 'NR>1{
  m=$1; n[m]++;
  if($3>0) af[m]++;
  if($4>0) tf[m]++;
  if($5 ~ /^[0-9]+$/){ lv[m]+=$5; lc[m]++; lv2[m]+=$5*$5 }
}
END{
  for(m in n){
    mean=(lc[m]?lv[m]/lc[m]:0); sd=(lc[m]?sqrt(lv2[m]/lc[m]-mean*mean):0);
    printf "%-9s n=%d  liveness_alarm_fired=%d/%d  watchdog_tripped=%d/%d  trip_level=%.1f+/-%.1f cm\n", m, n[m], af[m], n[m], tf[m], n[m], mean, sd
  }
}' "$CSV"
echo "(full per-trial data in results_fdi.csv)"
