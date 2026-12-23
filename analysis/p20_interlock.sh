#!/usr/bin/env bash
# Phase 2.0 (3): interlock (watchdog) detection-to-command latency + benign
# false trips over >=300 polls.
#  - latency trials: run the adaptive attacker (forces pump ON, real level rises);
#    measure T(watchdog SAFETY TRIP) - T(PLC level first >= SAFETY_LIMIT=95),
#    from the watchdog log and a PLC level sampler sharing the same clock.
#  - benign soak: no attack; run the watchdog and count SAFETY TRIP over >=300
#    of its 0.5 s polls (>=150 s), expect 0.
# Isolated lab only. Attacker uses its own container caps; no host sudo/iptables.
set -u
cd ~/ics-mitm-lab || exit 1
NLAT="${1:-30}"; SOAK_POLLS="${2:-320}"
OUT=~/ics-mitm-lab/figdata11/interlock; mkdir -p "$OUT"
OTNET=$(docker network ls --format '{{.Name}}' | grep ics_net | head -1)
ATK=$(docker compose ps -q attacker)
reset_latch(){ docker compose exec -T plc python3 -c "from pymodbus.client import ModbusTcpClient as M;c=M('127.0.0.1',port=502,timeout=3);c.connect();c.write_register(1,0);c.write_register(4,0);c.close()" 2>/dev/null; }

# ---------- detection-to-command latency ----------
echo "trial,cross95_s,trip_s,latency_s,trip_level" > "$OUT/latency.csv"
for i in $(seq 1 "$NLAT"); do
  docker compose start plc hmi ids attacker >/dev/null 2>&1
  docker network connect "$OTNET" "$ATK" --ip 172.20.0.30 >/dev/null 2>&1
  docker compose restart attacker hmi ids >/dev/null 2>&1
  docker compose exec -T ids sh -c 'rm -f /app/logs/watchdog.log' 2>/dev/null
  reset_latch; sleep 5
  docker compose exec -d ids sh -c 'python3 /app/defense/watchdog.py >> /app/logs/watchdog.out 2>&1'
  # PLC real-level sampler (shares the watchdog host clock: both use datetime.now)
  docker compose exec -d ids sh -c 'python3 -c "
import time,datetime
from pymodbus.client import ModbusTcpClient as M
c=M(\"127.0.0.1\",port=502,timeout=3);c.connect()
f=open(\"/app/logs/level_sampler.log\",\"w\")
while True:
    r=c.read_holding_registers(0,count=7)
    if not r.isError():
        f.write(datetime.datetime.now().isoformat()+\" LEVEL \"+str(r.registers[6])+\"\n\");f.flush()
    time.sleep(0.1)
"'
  sleep 2
  docker compose exec -d -e ADAPTIVE=1 attacker sh -c 'python3 /app/fdi_adaptive.py > /app/logs/attack.log 2>&1'
  sleep 20
  docker compose restart attacker >/dev/null 2>&1
  docker compose exec -T ids sh -c 'pkill -f level_sampler 2>/dev/null; cat /app/logs/watchdog.log' > "$OUT/wd_$i.log" 2>/dev/null
  docker compose exec -T ids sh -c 'cat /app/logs/level_sampler.log' > "$OUT/lvl_$i.log" 2>/dev/null
  reset_latch
done

# ---------- benign soak: false trips ----------
docker compose start plc hmi ids >/dev/null 2>&1
docker compose restart ids hmi >/dev/null 2>&1
docker compose exec -T ids sh -c 'rm -f /app/logs/watchdog.log /app/logs/watchdog.out' 2>/dev/null
reset_latch; sleep 5
docker compose exec -d ids sh -c 'python3 /app/defense/watchdog.py >> /app/logs/watchdog.out 2>&1'
SECS=$(( SOAK_POLLS / 2 + 10 ))
T0=$(date +%s.%N)
sleep "$SECS"
T1=$(date +%s.%N)
docker compose exec -T ids sh -c 'pkill -f watchdog 2>/dev/null; cat /app/logs/watchdog.out' > "$OUT/soak_watchdog.log" 2>/dev/null
# poll interval is fixed at 0.5 s in defense/watchdog.py; polls = elapsed / 0.5
awk -v a="$T0" -v b="$T1" 'BEGIN{e=b-a; printf "elapsed_s %.2f\npolls %d\n", e, int(e/0.5)}' > "$OUT/soak_meta.txt"
cat "$OUT/soak_meta.txt"
reset_latch

python3 - "$OUT" "$SOAK_POLLS" <<'PY'
import glob,re,sys,csv,datetime as D,statistics as s,math
OUT=sys.argv[1]; TS=re.compile(r'^(\S+)\s'); rows=[]
for wf in sorted(glob.glob(f"{OUT}/wd_*.log"),key=lambda p:int(re.search(r'_(\d+)\.log',p).group(1))):
    i=int(re.search(r'_(\d+)\.log',wf).group(1)); lf=f"{OUT}/lvl_{i}.log"
    trip_t=trip_lvl=cross=None
    for ln in open(wf):
        if 'SAFETY TRIP' in ln:
            trip_t=D.datetime.fromisoformat(TS.match(ln).group(1))
            m=re.search(r'safe_level=(\d+)',ln); trip_lvl=int(m.group(1)) if m else None; break
    try:
        for ln in open(lf):
            t=D.datetime.fromisoformat(TS.match(ln).group(1)); v=int(re.search(r'LEVEL (\d+)',ln).group(1))
            if v>=95: cross=t; break
    except FileNotFoundError: pass
    lat=(trip_t-cross).total_seconds() if (trip_t and cross) else None
    rows.append((i,cross,trip_t,lat,trip_lvl))
with open(f"{OUT}/latency_computed.csv","w",newline="") as fo:
    w=csv.writer(fo); w.writerow(["trial","latency_s","trip_level"])
    for i,c,t,l,lv in rows: w.writerow([i,'NA' if l is None else round(l,4),lv if lv is not None else 'NA'])
lat=[r[3] for r in rows if r[3] is not None]
print(f"\nINTERLOCK trips: {sum(1 for r in rows if r[2] is not None)}/{len(rows)}")
if lat:
    m=s.mean(lat); sd=s.stdev(lat) if len(lat)>1 else 0; h=(2.045*sd/math.sqrt(len(lat))) if len(lat)>1 else 0
    print(f"detect->command latency_s mean={m:.4f} sd={sd:.4f} n={len(lat)} min={min(lat):.4f} max={max(lat):.4f} 95%CI~[{m-h:.4f},{m+h:.4f}]")
# soak
trips=sum(1 for ln in open(f"{OUT}/soak_watchdog.log") if 'SAFETY TRIP' in ln)
meta=dict(l.split() for l in open(f"{OUT}/soak_meta.txt"))
print(f"benign soak: SAFETY TRIP count = {trips} (expect 0) over {meta.get('polls','?')} polls ({meta.get('elapsed_s','?')} s)")
PY
