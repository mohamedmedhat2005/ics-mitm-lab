#!/usr/bin/env bash
# Usage: bash run_fdi.sh [naive|adaptive] [seconds]
set -u
MODE="${1:-naive}"; DUR="${2:-45}"
if [ "$MODE" = "adaptive" ]; then ADAPT=1; else ADAPT=0; MODE=naive; fi
cd ~/ics-mitm-lab
echo "===== FDI EXPERIMENT: $MODE (${DUR}s) ====="

docker compose start plc hmi ids attacker >/dev/null 2>&1; sleep 3
docker compose exec -T attacker test -f /app/fdi_adaptive.py || { echo "!! attacker file missing"; exit 1; }
docker compose exec -T hmi test -f /app/liveness_monitor.py || { echo "!! liveness file missing"; exit 1; }

docker compose restart attacker hmi ids >/dev/null 2>&1
docker compose exec -T attacker mkdir -p /app/logs
docker compose exec -T hmi sh -c 'rm -f /app/logs/liveness.log'
docker compose exec -T ids sh -c 'rm -f /app/logs/watchdog.log'
docker compose exec -T plc python3 -c "from pymodbus.client import ModbusTcpClient as M; c=M('127.0.0.1',port=502); c.connect(); c.write_register(4,0)" 2>/dev/null
echo "[*] settling 8s ..."; sleep 8

docker compose exec -d ids sh -c 'python3 /app/defense/watchdog.py >> /app/logs/watchdog.out 2>&1'
docker compose exec -d hmi python3 /app/liveness_monitor.py
sleep 2

echo "[*] attacker ($MODE) running ${DUR}s ..."
docker compose exec -d -e ADAPTIVE=$ADAPT attacker sh -c 'python3 -u /app/fdi_adaptive.py > /app/logs/attack.log 2>&1'
sleep "$DUR"

docker compose restart attacker >/dev/null 2>&1

echo; echo "------ ATTACKER log ------"
docker compose exec -T attacker sh -c 'grep -v "is-at ARP" /app/logs/attack.log 2>/dev/null' | tail -12
echo; echo "------ OPERATOR view + heartbeat (liveness monitor, spoofed channel) ------"
docker compose exec -T hmi sh -c 'cat /app/logs/liveness.log 2>/dev/null' | tail -45
echo; echo "------ WATCHDOG log ------"
docker compose exec -T ids sh -c 'cat /app/logs/watchdog.log 2>/dev/null || echo none'
echo; echo "------ VERDICT ------"
A=$(docker compose exec -T hmi sh -c 'grep -c ALARM /app/logs/liveness.log 2>/dev/null' | tr -dc 0-9)
T=$(docker compose exec -T ids sh -c 'grep -c TRIP /app/logs/watchdog.log 2>/dev/null' | tr -dc 0-9)
echo "mode=$MODE  liveness_alarms=${A:-0}  watchdog_trips=${T:-0}"
echo "===== END $MODE ====="
