#!/usr/bin/env bash
# Phase 2.0 (1b): interlock latency from the PLC log only, one sampler clock.
# Sampler logs ts, primary(reg0), redundant(reg6), safety(reg4) at 10 Hz.
# latency = T(first max(primary,redundant) >= 95) -> T(first safety == 1).
# Warm-up: confirm the watchdog printed its startup line (it polls right after)
# and settle before the attack. Per trial also records peak true level and
# whether the true level reached 100 cm. Isolated lab only; no host sudo.
set -u
cd ~/ics-mitm-lab || exit 1
N="${1:-30}"
OUT=~/ics-mitm-lab/figdata11/interlock_v2; rm -rf "$OUT"; mkdir -p "$OUT"
OTNET=$(docker network ls --format '{{.Name}}' | grep ics_net | head -1)
ATK=$(docker compose ps -q attacker)
reset_latch(){ docker compose exec -T plc python3 -c "from pymodbus.client import ModbusTcpClient as M;c=M('127.0.0.1',port=502,timeout=3);c.connect();c.write_register(1,0);c.write_register(4,0);c.close()" 2>/dev/null; }

for i in $(seq 1 "$N"); do
  docker compose start plc hmi ids attacker >/dev/null 2>&1
  docker network connect "$OTNET" "$ATK" --ip 172.20.0.30 >/dev/null 2>&1
  docker compose restart attacker hmi ids >/dev/null 2>&1
  docker compose exec -T ids sh -c 'rm -f /app/logs/watchdog.log /app/logs/watchdog.out /app/logs/level_sampler.log' 2>/dev/null
  reset_latch; sleep 5
  docker compose exec -d ids sh -c 'python3 /app/defense/watchdog.py >> /app/logs/watchdog.out 2>&1'
  # warm-up: wait until the watchdog has started (startup line present), then settle
  ok=0
  for _ in $(seq 1 20); do
    docker compose exec -T ids sh -c 'grep -q Watchdog /app/logs/watchdog.out 2>/dev/null' && { ok=1; break; }
    sleep 0.5
  done
  echo "trial $i watchdog_started=$ok"
  sleep 2
  docker compose exec -d ids sh -c 'python3 -c "
import time,datetime
from pymodbus.client import ModbusTcpClient as M
c=M(\"127.0.0.1\",port=502,timeout=3);c.connect()
f=open(\"/app/logs/level_sampler.log\",\"w\")
while True:
    r=c.read_holding_registers(0,count=7)
    if not r.isError():
        g=r.registers
        f.write(\"%s P %d R %d S %d\n\"%(datetime.datetime.now().isoformat(),g[0],g[6],g[4]));f.flush()
    time.sleep(0.1)
"'
  sleep 1
  docker compose exec -d -e ADAPTIVE=1 attacker sh -c 'python3 /app/fdi_adaptive.py > /app/logs/attack.log 2>&1'
  sleep 22
  docker compose restart attacker >/dev/null 2>&1
  docker compose exec -T ids sh -c 'cat /app/logs/level_sampler.log' > "$OUT/lvl_$i.log" 2>/dev/null
  docker compose exec -T ids sh -c 'cat /app/logs/watchdog.log' > "$OUT/wd_$i.log" 2>/dev/null
  reset_latch
done
docker compose restart attacker hmi ids >/dev/null 2>&1

python3 - "$OUT" <<'PY'
import glob,re,sys,csv,datetime as D,statistics as s,math
OUT=sys.argv[1]; TS=re.compile(r'^(\S+)\s')
rows=[]
for lf in sorted(glob.glob(f"{OUT}/lvl_*.log"),key=lambda p:int(re.search(r'_(\d+)\.log',p).group(1))):
    i=int(re.search(r'_(\d+)\.log',lf).group(1))
    cross=trip=None; peak=0; reached100=False
    for ln in open(lf):
        m=re.match(r'(\S+) P (\d+) R (\d+) S (\d+)',ln)
        if not m: continue
        t=D.datetime.fromisoformat(m.group(1)); P=int(m.group(2)); R=int(m.group(3)); S=int(m.group(4))
        tru=max(P,R); peak=max(peak,tru)
        if tru>=100: reached100=True
        if tru>=95 and cross is None: cross=t
        if S==1 and trip is None: trip=t
    lat=(trip-cross).total_seconds() if (cross and trip) else None
    rows.append((i,peak,reached100,None if lat is None else round(lat,4),trip is not None))
with open(f"{OUT}/latency_v2.csv","w",newline="") as fo:
    w=csv.writer(fo); w.writerow(["trial","peak_true_cm","reached_100","latency_s","tripped"])
    for i,pk,r100,l,tp in rows: w.writerow([i,pk,int(r100),'NA' if l is None else l,int(tp)])
lat=[r[3] for r in rows if r[3] is not None]
trips=sum(1 for r in rows if r[4])
deliv=sum(1 for r in rows if r[1]>=95)
print(f"\nINTERLOCK v2: trips {trips}/{len(rows)}  (attack delivered level>=95 in {deliv}/{len(rows)} trials)")
print("non-delivered trials (peak<95):", [(r[0],r[1]) for r in rows if r[1]<95])
if lat:
    m=s.mean(lat); sd=s.stdev(lat) if len(lat)>1 else 0; h=(2.045*sd/math.sqrt(len(lat))) if len(lat)>1 else 0
    print(f"latency_s (T(level>=95)->T(latch=1)) mean={m:.4f} sd={sd:.4f} n={len(lat)} min={min(lat):.4f} max={max(lat):.4f} 95%CI~[{m-h:.4f},{m+h:.4f}]")
PY
