#!/usr/bin/env bash
set -u
cd ~/ics-mitm-lab || exit 1
OUT=~/ics-mitm-lab/figdata3c; mkdir -p "$OUT"; : > "$OUT/MANIFEST.txt"
SOAK_MIN="${SOAK_MIN:-10}"
FDI="/app/fdi_adaptive.py"
note(){ echo "[$(date -u +%T)] $*"; }
PLC_READALL='from pymodbus.client import ModbusTcpClient as M;c=M("127.0.0.1",port=502,timeout=3);c.connect();r=c.read_holding_registers(0,count=10);print(",".join(str(x) for x in r.registers) if not r.isError() else "ERR");c.close()'
PLC_RESET='from pymodbus.client import ModbusTcpClient as M;c=M("127.0.0.1",port=502,timeout=3);c.connect();c.write_register(4,0);c.write_register(1,0);c.close()'
( note "B5 looped-replay + liveness detectors"
  echo "-- capturing 20 real register snapshots --"
  for i in $(seq 1 20); do docker compose exec -T plc python3 -c "$PLC_READALL"; sleep 0.5; done > "$OUT/_regs.csv" 2>/dev/null
  python3 - "$OUT/_regs.csv" <<'PY'
import sys
rows=[r.strip().split(",") for r in open(sys.argv[1]) if r.strip() and "ERR" not in r]
if len(rows)<5: print("not enough register samples"); raise SystemExit
cols=list(zip(*[[int(x) for x in r] for r in rows]))
best=None
for idx,col in enumerate(cols):
    d=[(b-a) for a,b in zip(col,col[1:])]; ones=sum(1 for x in d if x==1)
    if best is None or ones>best[1]: best=(idx,ones,col)
hb_idx,ones,hb=best
print(f"heartbeat register = reg{hb_idx} (advanced by 1 in {ones}/{len(hb)-1} steps)")
base=list(hb); WRAP=65536
naive=[base[-1]]*60
adaptive=[(base[-1]+i)%WRAP for i in range(60)]
block=base[-8:] if len(base)>=8 else base
looped=[block[i%len(block)] for i in range(60)]
def cur(seq):
    a=0
    for x,y in zip(seq,seq[1:]):
        if x==y: a+=1
    return a
def mono(seq):
    a=0
    for x,y in zip(seq,seq[1:]):
        if (y-x)%WRAP!=1: a+=1
    return a
print("\nattack      | current(h==h_last) | fixed(monotonic+rate)")
for nm,seq in [("naive ",naive),("adaptive",adaptive),("looped",looped)]:
    c="DETECT" if cur(seq)>0 else "MISS"; m="DETECT" if mono(seq)>0 else "MISS"
    print(f"{nm:11s} | {c:18s} | {m}")
print("\nExpected: naive DETECT/DETECT; adaptive MISS/MISS (needs HMAC); looped MISS/DETECT  <-- M6")
PY
) > "$OUT/b5_liveness_fix.txt" 2>&1
echo "b5_liveness_fix.txt" >> "$OUT/MANIFEST.txt"
( note "B6 benign soak (${SOAK_MIN} min) with impairment"
  if docker compose exec -T hmi sh -c 'command -v tc >/dev/null'; then
    docker compose exec -T hmi sh -c 'tc qdisc add dev eth0 root netem delay 20ms 5ms loss 1% 2>/dev/null' && echo "netem applied" || echo "netem not applied (clean)"
  else echo "tc not in hmi; soak without impairment"; fi
  docker compose exec -T hmi sh -c 'rm -f /app/logs/liveness.log' 2>/dev/null
  docker compose exec -d hmi python3 /app/liveness_monitor.py
  echo "soaking ${SOAK_MIN} min BENIGN (no attack)..."; sleep $(( SOAK_MIN*60 ))
  ALARMS=$(docker compose exec -T hmi sh -c 'grep -ci "alarm\|stale\|alert" /app/logs/liveness.log 2>/dev/null' | tr -dc '0-9'); ALARMS=${ALARMS:-0}
  docker compose exec -T hmi sh -c 'tc qdisc del dev eth0 root 2>/dev/null' || true
  echo "false_alarms_in_${SOAK_MIN}min: $ALARMS"
  python3 - "$ALARMS" "$SOAK_MIN" <<'PY'
import sys
a=int(sys.argv[1]); mins=float(sys.argv[2]); hrs=mins/60.0
print(f"false alarms: {a} over {mins:.0f} min = {a/hrs if hrs else 0:.2f}/hour")
if a==0:
    n=int(mins*60); print(f"0 alarms over ~{n} polls -> rule-of-three 95% UB ~ {3.0/n*3600:.2f}/hour")
PY
) > "$OUT/b6_soak.txt" 2>&1
echo "b6_soak.txt" >> "$OUT/MANIFEST.txt"
( note "B8 overflow metrics (naive, no interlock)"
  docker compose restart plc hmi ids attacker >/dev/null 2>&1; sleep 4
  ATT=$(docker compose ps -q attacker); docker network connect ics-mitm-lab_ics_net "$ATT" --ip 172.20.0.30 >/dev/null 2>&1
  docker compose exec -T plc python3 -c "$PLC_RESET" 2>/dev/null
  docker compose exec -d hmi python3 /app/liveness_monitor.py
  docker compose exec -T hmi sh -c 'rm -f /app/logs/liveness.log' 2>/dev/null; sleep 2
  START=$(date +%s.%N)
  docker compose exec -d -e ADAPTIVE=0 attacker sh -c "python3 $FDI > /app/logs/attack.log 2>&1"
  echo "ts,real_level" > "$OUT/b8_levels.csv"
  for i in $(seq 1 120); do
    T=$(date +%s.%N)
    L=$(docker compose exec -T plc python3 -c 'from pymodbus.client import ModbusTcpClient as M;c=M("127.0.0.1",port=502,timeout=2);c.connect();r=c.read_holding_registers(0,count=1);print(r.registers[0] if not r.isError() else -1);c.close()' 2>/dev/null | tr -dc '0-9-')
    echo "$(python3 -c "print(f'{$T-$START:.2f}')"),${L:-ERR}" >> "$OUT/b8_levels.csv"
    [ -n "$L" ] && [ "$L" != "-1" ] && [ "$L" -ge 120 ] && break
    sleep 0.5
  done
  docker compose restart attacker >/dev/null 2>&1
  python3 - "$OUT/b8_levels.csv" <<'PY'
import sys,csv
rows=[r for r in csv.DictReader(open(sys.argv[1])) if r["real_level"] not in ("ERR","-1","")]
if len(rows)<3: print("not enough samples"); raise SystemExit
t=[float(r["ts"]) for r in rows]; L=[int(r["real_level"]) for r in rows]
def first_ge(v):
    for ti,li in zip(t,L):
        if li>=v: return ti
    return None
tto=first_ge(100); tthr=first_ge(95); spill=0.0
for (a,la),(b,lb) in zip(zip(t,L),zip(t[1:],L[1:])):
    spill+=max(0,((la-100)+(lb-100))/2.0)*(b-a)
print(f"samples={len(rows)} peak_level={max(L)} cm")
print(f"time_to_threshold_95 = {None if tthr is None else round(tthr,1)} s")
print(f"time_to_overflow_100 = {None if tto is None else round(tto,1)} s")
print(f"operator_blind_duration ~= {round(t[-1],1)} s")
print(f"spilled_volume_proxy = {round(spill,1)} cm*s")
PY
  echo "-- liveness tail (time-to-alarm) --"; docker compose exec -T hmi sh -c 'tail -5 /app/logs/liveness.log' 2>/dev/null
) > "$OUT/b8_metrics.txt" 2>&1
echo "b8_metrics.txt" >> "$OUT/MANIFEST.txt"
echo "=== run_v3 done $(date -u) ===" | tee -a "$OUT/MANIFEST.txt"
ls -1 "$OUT"
