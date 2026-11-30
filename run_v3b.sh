#!/usr/bin/env bash
set -u
cd ~/ics-mitm-lab || exit 1
OUT=~/ics-mitm-lab/figdata3c; mkdir -p "$OUT"
SOAK_MIN="${SOAK_MIN:-3}"
docker compose restart plc hmi ids >/dev/null 2>&1; sleep 4
docker compose exec -T plc python3 -c 'from pymodbus.client import ModbusTcpClient as M;c=M("127.0.0.1",port=502,timeout=3);c.connect();c.write_register(4,0);c.write_register(1,0);c.close()' 2>/dev/null
docker compose exec -T hmi sh -c 'rm -f /app/logs/liveness.log' 2>/dev/null
docker compose exec -d hmi python3 /app/liveness_monitor.py
echo "benign soak ${SOAK_MIN} min (heartbeat + false alarms)..."; sleep $(( SOAK_MIN*60 ))
docker compose exec -T hmi sh -c 'cat /app/logs/liveness.log' > "$OUT/_benign_liveness.log" 2>/dev/null
{
echo "[B6-fix] benign soak ${SOAK_MIN} min"
TOTAL=$(grep -c 'alarmed=' "$OUT/_benign_liveness.log"); ATRUE=$(grep -c 'alarmed=True' "$OUT/_benign_liveness.log")
echo "total polls: ${TOTAL:-0}   false_alarms(alarmed=True): ${ATRUE:-0}"
python3 - "${ATRUE:-0}" "$SOAK_MIN" "${TOTAL:-0}" <<'PY'
import sys
a=int(sys.argv[1]); mins=float(sys.argv[2]); n=int(sys.argv[3]); hrs=mins/60.0
print(f"false alarms {a} over {mins:.0f} min = {a/hrs if hrs else 0:.2f}/hour")
if a==0 and n>0: print(f"0/{n} polls -> rule-of-three 95% UB ~ {3.0/n*3600:.2f}/hour")
PY
} > "$OUT/b6_soak.txt" 2>&1
{
echo "[B5-fix] liveness detectors on REAL captured heartbeat"
grep -oE 'hb=[0-9]+' "$OUT/_benign_liveness.log" | grep -oE '[0-9]+' | head -60 > "$OUT/_hb.txt"
python3 - "$OUT/_hb.txt" <<'PY'
import sys
hb=[int(x) for x in open(sys.argv[1]) if x.strip().isdigit()]
if len(hb)<8: print(f"only {len(hb)} heartbeat samples"); raise SystemExit
WRAP=65536; base=hb
naive=[base[-1]]*60; adaptive=[(base[-1]+i)%WRAP for i in range(60)]
block=base[-8:]; looped=[block[i%len(block)] for i in range(60)]
def cur(s): return sum(1 for x,y in zip(s,s[1:]) if x==y)
def mono(s): return sum(1 for x,y in zip(s,s[1:]) if (y-x)%WRAP!=1)
print(f"captured {len(hb)} real heartbeat samples")
print("attack     | current(h==h_last) | fixed(monotonic)")
for nm,s in [("naive",naive),("adaptive",adaptive),("looped",looped)]:
    print(f"{nm:10s} | {'DETECT' if cur(s)>0 else 'MISS':18s} | {'DETECT' if mono(s)>0 else 'MISS'}")
print("Expected: naive D/D ; adaptive MISS/MISS ; looped MISS/DETECT  <-- M6")
PY
} > "$OUT/b5_liveness_fix.txt" 2>&1
echo "DONE"
