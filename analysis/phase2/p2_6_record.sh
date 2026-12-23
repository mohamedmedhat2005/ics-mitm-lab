#!/usr/bin/env bash
# Phase 2.6 - record NEW independent liveness recordings (never seen in training),
# >=4 per class (benign/static-naive/adaptive), same logger (liveness_monitor.py
# ORIGINAL mode -> "poll level= hb=" lines) and same attacker as the training set.
# Written to figdata11/p26_newrec/ with held-out names (liv_*_hN.log).
set -u
ROUNDS="${1:-4}"; DUR="${2:-60}"
cd ~/ics-mitm-lab || exit 1
OUT=figdata11/p26_newrec; mkdir -p "$OUT"
reset_latch(){ docker compose exec -T plc python3 -c "from pymodbus.client import ModbusTcpClient as M;c=M('127.0.0.1',port=502);c.connect();c.write_register(4,0);c.close()" 2>/dev/null; }
collect(){ # kind label r
  docker compose restart plc hmi ids attacker >/dev/null 2>&1; sleep 6; reset_latch
  docker compose exec -T attacker mkdir -p /app/logs >/dev/null 2>&1
  docker compose exec -T hmi sh -c 'rm -f /app/logs/liveness.log'
  docker compose exec -d -e LIVENESS_FIX=0 hmi python3 /app/liveness_monitor.py
  if [ "$1" != normal ]; then
    ADAPT=$([ "$1" = adaptive ] && echo 1 || echo 0)
    docker compose exec -d -e ADAPTIVE="$ADAPT" attacker sh -c 'python3 -u /app/fdi_adaptive.py > /app/logs/attack.log 2>&1'
  fi
  sleep "$DUR"
  docker compose restart attacker >/dev/null 2>&1
  docker compose cp hmi:/app/logs/liveness.log "$OUT/liv_${2}_h${3}.log" >/dev/null 2>&1
  echo "  saved $OUT/liv_${2}_h${3}.log ($(grep -c poll "$OUT/liv_${2}_h${3}.log" 2>/dev/null) rows)"
}
for r in $(seq 1 "$ROUNDS"); do
  echo "=== round $r/$ROUNDS ==="
  collect normal   normal          "$r"
  collect naive    attack_naive    "$r"
  collect adaptive attack_adaptive "$r"
done
echo "=== recorded $(ls $OUT/liv_*.log 2>/dev/null | wc -l) new held-out recordings ==="
