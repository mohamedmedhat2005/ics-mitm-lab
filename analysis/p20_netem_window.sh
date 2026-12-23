#!/usr/bin/env bash
# Phase 2.0 (2b): liveness netem window, with netem ACTUALLY applied.
# The hmi image has no tc, and ids (which shares the PLC netns) previously
# lacked NET_ADMIN, so earlier netem attempts failed ("Operation not permitted").
# ids now has NET_ADMIN (docker-compose.yml); recreate it, apply netem on the
# PLC interface via ids, verify with `tc qdisc show`, prove the impairment is
# real with an RTT probe, then run the liveness monitor for 60 s with the PLC
# alive -> the heartbeat must keep advancing and raise 0 false alarms.
# Only the ids container is recreated; plc is never restarted (that would drop
# the netem qdisc with the netns). Isolated lab; no host sudo/iptables.
set -u
cd ~/ics-mitm-lab || exit 1
OUT=~/ics-mitm-lab/figdata11/netem_window; rm -rf "$OUT"; mkdir -p "$OUT"
rtt(){ docker compose exec -T hmi python3 -c '
import time
from pymodbus.client import ModbusTcpClient as M
c=M("172.20.0.10",port=502,timeout=5);c.connect()
import statistics as s
d=[]
for _ in range(30):
    t=time.perf_counter(); r=c.read_holding_registers(0,count=6); d.append((time.perf_counter()-t)*1000)
c.close()
print("rtt_ms mean=%.2f p50=%.2f max=%.2f n=%d"%(s.mean(d),s.median(d),max(d),len(d)))'; }

echo "=== recreate ids with NET_ADMIN ===" | tee "$OUT/netem_window.txt"
docker compose up -d ids >/dev/null 2>&1; sleep 4
docker compose exec -T ids sh -c 'grep -o "CapEff.*" /proc/1/status 2>/dev/null' >/dev/null 2>&1

echo "--- baseline RTT (no netem) ---" | tee -a "$OUT/netem_window.txt"
rtt | tee "$OUT/rtt_off.txt" | tee -a "$OUT/netem_window.txt"

echo "--- apply netem via ids on plc eth0: delay 30+/-10ms, loss 2% ---" | tee -a "$OUT/netem_window.txt"
docker compose exec -T ids sh -c 'tc qdisc replace dev eth0 root netem delay 30ms 10ms loss 2%' 2>&1 | tee "$OUT/tc_apply.txt" | tee -a "$OUT/netem_window.txt"
echo "--- tc qdisc show dev eth0 (evidence) ---" | tee -a "$OUT/netem_window.txt"
docker compose exec -T ids sh -c 'tc qdisc show dev eth0' 2>&1 | tee "$OUT/tc_show.txt" | tee -a "$OUT/netem_window.txt"
echo "--- RTT with netem on (should be ~30ms higher) ---" | tee -a "$OUT/netem_window.txt"
rtt | tee "$OUT/rtt_on.txt" | tee -a "$OUT/netem_window.txt"

echo "--- liveness monitor 60s, PLC alive + netem on (expect 0 false alarms, hb advancing) ---" | tee -a "$OUT/netem_window.txt"
docker compose restart hmi >/dev/null 2>&1; sleep 4
docker compose exec -T hmi sh -c 'rm -f /app/logs/liveness.log' 2>/dev/null
docker compose exec -T plc python3 -c "from pymodbus.client import ModbusTcpClient as M;c=M('127.0.0.1',port=502,timeout=3);c.connect();c.write_register(4,0);c.close()" 2>/dev/null
docker compose exec -d -e LIVENESS_FIX=0 hmi python3 /app/liveness_monitor.py
sleep 62
docker compose exec -T hmi sh -c 'cat /app/logs/liveness.log' > "$OUT/liveness.log" 2>/dev/null
docker compose restart hmi >/dev/null 2>&1

echo "--- clear netem, verify removed ---" | tee -a "$OUT/netem_window.txt"
docker compose exec -T ids sh -c 'tc qdisc del dev eth0 root' 2>&1 | tee -a "$OUT/netem_window.txt"
docker compose exec -T ids sh -c 'tc qdisc show dev eth0' 2>&1 | tee "$OUT/tc_show_after.txt" | tee -a "$OUT/netem_window.txt"

python3 - "$OUT" <<'PY' | tee -a "$OUT/netem_window.txt"
import re,sys
OUT=sys.argv[1]
hbs=[]; alarms=0; polls=0
for ln in open(f"{OUT}/liveness.log"):
    if 'ALARM' in ln: alarms+=1
    m=re.search(r'poll level=\d+ hb=(\d+)',ln)
    if m: polls+=1; hbs.append(int(m.group(1)))
adv = (len(set(hbs))>1) if hbs else False
print(f"\nNETEM window: {polls} polls, {alarms} false ALARM, heartbeat advanced={adv} (distinct hb values={len(set(hbs))})")
PY
