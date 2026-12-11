#!/usr/bin/env bash
set -u
ROUNDS="${1:-3}"; DUR="${2:-80}"
cd ~/ics-mitm-lab
reset_latch() { docker compose exec -T plc python3 -c "from pymodbus.client import ModbusTcpClient as M; c=M('127.0.0.1',port=502); c.connect(); c.write_register(4,0)" 2>/dev/null; }
collect() {
  docker compose restart plc hmi ids attacker >/dev/null 2>&1; sleep 6; reset_latch
  docker compose exec -T attacker mkdir -p /app/logs >/dev/null 2>&1
  docker compose exec -T hmi sh -c 'rm -f /app/logs/liveness.log'
  docker compose exec -d hmi python3 /app/liveness_monitor.py
  if [ "$1" != "normal" ]; then
    ADAPT=$([ "$1" = "adaptive" ] && echo 1 || echo 0)
    docker compose exec -d -e ADAPTIVE="$ADAPT" attacker sh -c 'python3 -u /app/fdi_adaptive.py > /app/logs/attack.log 2>&1'
  fi
  sleep "$DUR"
  docker compose restart attacker >/dev/null 2>&1
  docker compose cp hmi:/app/logs/liveness.log "./liv_${2}_${3}.log" >/dev/null 2>&1
  echo "  saved liv_${2}_${3}.log ($(grep -c poll "liv_${2}_${3}.log") rows)"
}
for r in $(seq 1 "$ROUNDS"); do
  echo "=== round $r / $ROUNDS ==="
  collect normal   normal          "$r"
  collect naive    attack_naive    "$r"
  collect adaptive attack_adaptive "$r"
done
echo "=== done -> $(ls liv_*.log | wc -l) log files ==="; ls liv_*.log
