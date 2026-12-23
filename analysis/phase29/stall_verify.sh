#!/usr/bin/env bash
# One-trial stall verification for a given INTERLOCK_FAILSAFE value, using the VALIDATED
# mount mechanism (analysis/phase2/dc.plc_failsafe.yml bind-mounts the current plc_server.py
# + shared/, and sets the env) -- the same mechanism that produced the Table IV loss-of-signal
# result, so this does not depend on any image rebuild. Drives the pump on, arms + then
# SIGSTOPs the watchdog before 95 cm, and records whether the PLC trips ON ITS OWN.
# Usage: stall_verify.sh <FS 0|1>
set -u
cd ~/ics-mitm-lab || exit 1
FS=${1:?INTERLOCK_FAILSAFE value (0|1) required}
PLCC=ics-mitm-lab-plc-1; IDSC=ics-mitm-lab-ids-1
COMPOSE="docker compose -f docker-compose.yml -f docker-compose.override.yml -f analysis/phase2/dc.plc_failsafe.yml"
OUT="figdata14/stall_inject/verify"; mkdir -p "$OUT"

echo "===== VERIFY: INTERLOCK_FAILSAFE=$FS (mounted code) ====="
INTERLOCK_FAILSAFE=$FS $COMPOSE up -d --force-recreate plc >/dev/null 2>&1
sleep 4
# ids shares plc's netns -> it must be RECREATED (not just restarted) to re-attach to the new plc
INTERLOCK_FAILSAFE=$FS $COMPOSE up -d --force-recreate ids >/dev/null 2>&1
sleep 3
echo "  PLC env: $(docker exec "$PLCC" sh -c 'echo INTERLOCK_FAILSAFE=$INTERLOCK_FAILSAFE')"
docker exec "$IDSC" sh -c 'mkdir -p /app/shared /app/logs' 2>/dev/null
docker cp shared/config.py "$IDSC:/app/shared/config.py" >/dev/null 2>&1
docker cp defense/watchdog.py "$IDSC:/tmp/wd.py" >/dev/null 2>&1
docker cp analysis/phase29/stall_poller.py "$IDSC:/tmp/stall_poller.py" >/dev/null 2>&1
docker cp analysis/phase2/pump_forcer.py "$PLCC:/tmp/pf.py" >/dev/null 2>&1

# drain to a low start level
docker exec -i "$PLCC" python3 - <<'PY'
import time
from pymodbus.client import ModbusTcpClient as M
c=M("127.0.0.1",port=502,timeout=2,retries=0); c.connect(); t0=time.time()
while time.time()-t0<60:
    c.write_register(1,0); c.write_register(2,1); c.write_register(4,0)
    r=c.read_holding_registers(0,count=7).registers
    if max(r[0],r[6])<=72: break
    time.sleep(1.0)
print("start_level=",max(r[0],r[6]))
PY

# fresh watchdog -> writes reg9 (arms the fail-safe)
docker exec "$IDSC" sh -c 'rm -f /tmp/wdout.txt; python3 /tmp/wd.py > /tmp/wdout.txt 2>&1 & echo $! > /tmp/wd.pid'
for _ in $(seq 1 16); do docker exec "$IDSC" sh -c 'grep -q "redundant-sensor cross-check" /tmp/wdout.txt' 2>/dev/null && break; sleep 0.5; done
WDPID=$(docker exec "$IDSC" sh -c 'cat /tmp/wd.pid' | tr -dc 0-9)

# confirm reg9 UPDATES (read twice, 1s apart, over loopback)
docker exec -i "$PLCC" python3 - <<'PY'
import time
from pymodbus.client import ModbusTcpClient as M
c=M("127.0.0.1",port=502,timeout=2,retries=0); c.connect()
a=c.read_holding_registers(9,count=1); av=None if a.isError() else a.registers[0]
time.sleep(1.1)
b=c.read_holding_registers(9,count=1); bv=None if b.isError() else b.registers[0]
print(f"  reg9 check: t0={av} t1={bv} updating={av is not None and bv is not None and av!=bv}")
PY

# clear latch
docker exec -i "$PLCC" python3 - <<'PY'
from pymodbus.client import ModbusTcpClient as M
c=M("127.0.0.1",port=502,timeout=2,retries=0); c.connect()
c.write_register(4,0); c.write_register(1,0); c.write_register(2,1)
PY

echo "  wd_pid=$WDPID -- forcing pump on + SIGSTOP watchdog at level>=88 ..."
docker exec -d "$PLCC" sh -c 'python3 /tmp/pf.py 40 > /tmp/pf.out 2>&1'
# poller: SIGSTOP at level>=88 (fallback 15s), sample 35s
docker exec "$IDSC" sh -c "python3 /tmp/stall_poller.py $WDPID 88 15 35 /tmp/verify_res.json /tmp/verify_trace.csv" 2>&1 | tail -1
docker cp "$IDSC:/tmp/verify_res.json" "$OUT/verify_fs${FS}.json" >/dev/null 2>&1
docker cp "$IDSC:/tmp/verify_trace.csv" "$OUT/verify_fs${FS}_trace.csv" >/dev/null 2>&1
# cleanup this trial
docker exec "$PLCC" sh -c 'kill $(pgrep -f pf.py) 2>/dev/null' 2>/dev/null
docker exec "$IDSC" sh -c '[ -f /tmp/wd.pid ] && kill -KILL $(cat /tmp/wd.pid) 2>/dev/null; rm -f /tmp/wd.pid' 2>/dev/null
echo "  --- result (fs=$FS) ---"
python3 -c "
import json
r=json.load(open('$OUT/verify_fs${FS}.json'))
print('   stopped=',r['stopped'],'wd_state_after_stop=',r['wd_state_after_stop'],'ihb_frozen=',(r.get('ihb_freeze_check') or {}).get('frozen'))
print('   level_at_stop=',r['level_at_stop'],'safety_at_stop=',r['safety_at_stop'])
print('   peak_level=',r['peak_level'],'final_safety=',r['final_safety'])
print('   first_safe_elapsed_s=',r['first_safe_elapsed_s'],'time_to_safe_from_stop_s=',r['time_to_safe_from_stop_s'])
"
