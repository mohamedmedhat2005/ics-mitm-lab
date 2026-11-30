#!/usr/bin/env bash
set -u
cd ~/ics-mitm-lab
OUT=~/ics-mitm-lab/figdata.txt
: > "$OUT"
OTNET=$(docker network ls --format '{{.Name}}' | grep ics_net | head -1)
FW=$(docker ps -qf name=modbusfw); FWIP=$(docker inspect -f '{{(index .NetworkSettings.Networks "ics-mitm-lab_ics_net").IPAddress}}' "$FW" 2>/dev/null)
MC=$(docker ps -qf name=mtls-client); MCIP=$(docker inspect -f '{{(index .NetworkSettings.Networks "ics-mitm-lab_ics_net").IPAddress}}' "$MC" 2>/dev/null)
echo "### FIGDATA $(date -u +%FT%TZ)  FWIP=$FWIP MCIP=$MCIP ###" >> "$OUT"
run_attack () {
  local tag="$1"
  docker compose up -d --force-recreate ids >/dev/null 2>&1
  docker compose restart hmi attacker >/dev/null 2>&1
  docker network connect "$OTNET" "$(docker compose ps -q attacker)" --ip 172.20.0.30 >/dev/null 2>&1
  docker compose exec -T hmi sh -c 'rm -f /app/logs/liveness.log'
  docker compose exec -T plc python3 -c "from pymodbus.client import ModbusTcpClient as M; c=M('127.0.0.1',port=502); c.connect(); c.write_register(4,0)" 2>/dev/null
  sleep 6
  if [ "$tag" = wd ]; then docker compose exec -d ids sh -c 'python3 /app/defense/watchdog.py >/dev/null 2>&1'; fi
  docker compose exec -d hmi python3 /app/liveness_monitor.py
  sleep 2
  docker compose exec -d -e ADAPTIVE=0 attacker sh -c 'python3 /app/fdi_adaptive.py > /app/logs/attack.log 2>&1'
  echo "[*] $tag run, 45s ..."; sleep 45
  docker compose restart attacker >/dev/null 2>&1
  echo "=== TANK_$tag ===" >> "$OUT"
  docker compose logs plc --timestamps --tail 130 2>/dev/null | grep 'level=' >> "$OUT"
  echo "=== OPERATOR_$tag ===" >> "$OUT"
  docker compose exec -T hmi sh -c 'cat /app/logs/liveness.log' >> "$OUT"
}
run_attack wd
run_attack nowd
echo "=== LATENCY ===" >> "$OUT"
docker compose exec -T hmi python3 - <<PY >> "$OUT"
import time
from pymodbus.client import ModbusTcpClient as M
def once(ip,n=150):
    c=M(ip,port=502,timeout=5)
    if not c.connect(): return None
    c.read_holding_registers(0,count=1)
    t=time.perf_counter()
    for _ in range(n): c.read_holding_registers(0,count=1)
    c.close(); return (time.perf_counter()-t)/n*1000
for nm,ip in [('direct','172.20.0.10'),('firewall','$FWIP'),('mtls','$MCIP')]:
    for r in range(10):
        v=once(ip)
        print('LAT,%s,%d,%.4f' % (nm, r, v if v else -1))
PY
echo "=== RESULTS_FDI_CSV ===" >> "$OUT"
cat ~/ics-mitm-lab/results_fdi.csv >> "$OUT" 2>/dev/null || echo "MISSING results_fdi.csv" >> "$OUT"
echo "### END ###" >> "$OUT"
echo "DONE: wrote $OUT ($(wc -l < "$OUT") lines) -- attach figdata.txt to the chat"
