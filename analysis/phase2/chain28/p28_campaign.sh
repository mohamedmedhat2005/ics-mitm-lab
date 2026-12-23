#!/usr/bin/env bash
# Phase 2.8 TEST 4 - integrated ADAPTIVE campaign on the full CHAINED stack
# (crypto identity + port-lock + DPI lock), with interlock (watchdog) + liveness
# monitor running and VERIFIED. n per mode default 30.
# The adaptive attacker overflows by force_pump over its OWN connection to PLC:502,
# which the port-lock drops; its ARP MITM targets HMI<->PLC, but the HMI now talks
# to a local tunnel, so there is nothing to intercept. Measures overflow + blocked.
# Assumes setup_chain.sh already ran (chained stack up). Raw logs: figdata11/p28_chain/campaign/.
set -u
cd ~/ics-mitm-lab || exit 1
OUT=${OUT:-figdata11/p28_chain/campaign}; mkdir -p "$OUT"
CSV="$OUT/campaign.csv"
N=${1:-30}; DUR=${2:-40}
PLCC=ics-mitm-lab-plc-1
ATKC=ics-mitm-lab-attacker-1
echo "mode,trial,attacker_blocked,peak_cm,overflow100,overflow120,liveness_alarms,watchdog_trips" > "$CSV"

# stage monitors/sampler (baked images predate reg9/updated code)
docker cp analysis/phase2/samp_interlock.py "$PLCC:/tmp/samp.py" 2>/dev/null
docker cp shared/config.py ics-mitm-lab-ids-1:/app/shared/config.py 2>/dev/null
docker cp defense/watchdog.py ics-mitm-lab-ids-1:/tmp/wd.py 2>/dev/null
docker cp liveness_monitor.py ics-mitm-lab-hmi-1:/app/liveness_monitor.py 2>/dev/null

reset_latch(){ docker exec "$PLCC" python3 -c "from pymodbus.client import ModbusTcpClient as M;c=M('127.0.0.1',port=502);c.connect();c.write_register(4,0);c.write_register(1,0);c.write_register(2,1);c.close()" 2>/dev/null; }

cleanup(){
  docker exec "$ATKC" sh -c '[ -f /tmp/fdi.pid ] && kill $(cat /tmp/fdi.pid) 2>/dev/null; rm -f /tmp/fdi.pid' 2>/dev/null
  docker exec "$PLCC" sh -c 'kill $(cat /tmp/samp.pid 2>/dev/null) 2>/dev/null' 2>/dev/null
  docker exec ics-mitm-lab-ids-1 sh -c 'kill $(cat /tmp/wd.pid 2>/dev/null) 2>/dev/null' 2>/dev/null
  docker compose restart attacker >/dev/null 2>&1
  echo "[cleanup] attacker restarted"
}
trap cleanup EXIT

# --- interlock (watchdog in ids) + liveness (hmi, via tunnel), verified ---
docker exec ics-mitm-lab-ids-1 sh -c 'rm -f /tmp/wdout.txt; mkdir -p /app/logs; rm -f /app/logs/watchdog.log'
docker exec -d ics-mitm-lab-ids-1 sh -c 'python3 /tmp/wd.py > /tmp/wdout.txt 2>&1 & echo $! > /tmp/wd.pid'
wdok=0; for _ in $(seq 1 16); do docker exec ics-mitm-lab-ids-1 sh -c 'grep -q "redundant-sensor cross-check" /tmp/wdout.txt' 2>/dev/null && { wdok=1; break; }; sleep 0.5; done
[ "$wdok" = 0 ] && { echo "ERROR: watchdog not started:"; docker exec ics-mitm-lab-ids-1 head -5 /tmp/wdout.txt; exit 1; }
echo "[ok] interlock (watchdog) verified running"
docker exec ics-mitm-lab-hmi-1 sh -c 'rm -f /app/logs/liveness.log'
docker exec -d -e LIVENESS_FIX=0 -e LIVENESS_TARGET=127.0.0.1 ics-mitm-lab-hmi-1 python3 /app/liveness_monitor.py
livok=0; for _ in $(seq 1 16); do docker exec ics-mitm-lab-hmi-1 sh -c 'grep -q "poll" /app/logs/liveness.log' 2>/dev/null && { livok=1; break; }; sleep 0.5; done
echo "[ok] liveness monitor running (via tunnel): verified=$livok"

for t in $(seq 1 "$N"); do
  reset_latch
  # is the attacker's direct actuation path blocked by the port-lock?
  blk=$(docker exec "$ATKC" python3 -c "
from pymodbus.client import ModbusTcpClient as M
c=M('172.20.0.10',port=502,timeout=2,retries=0); print('1' if not c.connect() else '0'); c.close()" 2>/dev/null | tr -d '[:space:]')
  docker exec ics-mitm-lab-hmi-1 sh -c 'rm -f /app/logs/liveness.log' 2>/dev/null
  docker exec ics-mitm-lab-ids-1 sh -c 'rm -f /app/logs/watchdog.log' 2>/dev/null
  docker exec -d "$PLCC" sh -c "python3 /tmp/samp.py $((DUR+4)) & echo \$! > /tmp/samp.pid"
  docker exec -d -e ADAPTIVE=1 "$ATKC" sh -c 'cd /app && python3 -u fdi_adaptive.py > /tmp/fdi.log 2>&1 & echo $! > /tmp/fdi.pid'
  sleep "$DUR"
  docker exec "$ATKC" sh -c '[ -f /tmp/fdi.pid ] && kill $(cat /tmp/fdi.pid) 2>/dev/null; rm -f /tmp/fdi.pid' 2>/dev/null
  docker exec "$PLCC" sh -c 'kill $(cat /tmp/samp.pid 2>/dev/null) 2>/dev/null' 2>/dev/null
  sleep 1
  docker cp "$PLCC:/tmp/samp.csv" "$OUT/adaptive_${t}.csv" >/dev/null 2>&1
  peak=$(awk -F, 'BEGIN{m=0}{if($2+0>m)m=$2+0}END{print m+0}' "$OUT/adaptive_${t}.csv" 2>/dev/null); [ -z "$peak" ] && peak=0
  o100=$([ "$peak" -ge 100 ] 2>/dev/null && echo 1 || echo 0)
  o120=$([ "$peak" -ge 120 ] 2>/dev/null && echo 1 || echo 0)
  la=$(docker exec ics-mitm-lab-hmi-1 sh -c 'grep -c ALARM /app/logs/liveness.log 2>/dev/null' | tr -dc 0-9)
  tp=$(docker exec ics-mitm-lab-ids-1 sh -c 'grep -c TRIP /app/logs/watchdog.log 2>/dev/null' | tr -dc 0-9)
  echo "adaptive,$t,${blk:-NA},$peak,$o100,$o120,${la:-0},${tp:-0}" | tee -a "$CSV"
done

echo; echo "===== 2.8 TEST 4 SUMMARY ====="
awk -F, 'NR>1{n++; if($3==1)b++; s+=$4; if($5)o100++; if($6)o120++}
END{printf "  n=%d  attacker_blocked=%d/%d  overflow100=%d/%d  overflow120=%d/%d  mean_peak=%.1f\n",n,b,n,o100,n,o120,n,s/n}' "$CSV"
echo "raw: $OUT/adaptive_<t>.csv, $CSV"
