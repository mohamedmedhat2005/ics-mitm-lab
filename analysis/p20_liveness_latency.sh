#!/usr/bin/env bash
# Phase 2.0 (1): liveness alarm latency under STATIC (naive) replay.
# For each trial: start the liveness monitor and the naive FDI attacker, let the
# replay freeze the heartbeat, record the first ALARM's measured stall duration
# ("for X.Xs"). Per-trial logs kept under figdata11/liveness_latency/.
# Isolated lab only. No sudo/iptables on the host (attacker sets its own rules
# inside its container, cleaned on its restart).
set -u
cd ~/ics-mitm-lab || exit 1
N="${1:-30}"; DUR="${2:-16}"
OUT=~/ics-mitm-lab/figdata11/liveness_latency; mkdir -p "$OUT"
CSV="$OUT/latency.csv"; echo "trial,stall_s,alarmed" > "$CSV"
OTNET=$(docker network ls --format '{{.Name}}' | grep ics_net | head -1)
ATK=$(docker compose ps -q attacker)

reset_latch(){ docker compose exec -T plc python3 -c "from pymodbus.client import ModbusTcpClient as M;c=M('127.0.0.1',port=502,timeout=3);c.connect();c.write_register(4,0);c.close()" 2>/dev/null; }

for i in $(seq 1 "$N"); do
  docker compose start plc hmi ids attacker >/dev/null 2>&1
  docker network connect "$OTNET" "$ATK" --ip 172.20.0.30 >/dev/null 2>&1
  docker compose restart attacker hmi >/dev/null 2>&1
  docker compose exec -T hmi sh -c 'rm -f /app/logs/liveness.log' 2>/dev/null
  reset_latch; sleep 5
  docker compose exec -d hmi python3 /app/liveness_monitor.py
  sleep 2
  docker compose exec -d -e ADAPTIVE=0 attacker sh -c 'python3 /app/fdi_adaptive.py > /app/logs/attack.log 2>&1'
  sleep "$DUR"
  docker compose restart attacker >/dev/null 2>&1
  docker compose exec -T hmi sh -c 'cat /app/logs/liveness.log' > "$OUT/trial_$i.log" 2>/dev/null
  S=$(grep -m1 'ALARM' "$OUT/trial_$i.log" | grep -o 'for [0-9.]*s' | grep -o '[0-9.]*')
  AL=$([ -n "$S" ] && echo 1 || echo 0)
  echo "$i,${S:-NA},$AL" | tee -a "$CSV"
done
reset_latch
# Precise latency per trial from ISO timestamps: T(first ALARM) - T(last poll
# where hb changed before it). The log's "for X.Xs" field is only .1f-rounded.
python3 - "$OUT" <<'PY'
import glob,os,re,sys,csv,statistics as s,datetime as D,math
OUT=sys.argv[1]; TS=re.compile(r'^(\S+)\s'); HB=re.compile(r'hb=(-?\d+)')
rows=[]
for f in sorted(glob.glob(f"{OUT}/trial_*.log"),key=lambda p:int(re.search(r'_(\d+)\.log',p).group(1))):
    tn=int(re.search(r'_(\d+)\.log',f).group(1)); last_change=None; last_hb=None; lat=None
    for ln in open(f):
        t=D.datetime.fromisoformat(TS.match(ln).group(1)) if TS.match(ln) else None
        if t is None: continue
        if 'ALARM' in ln and 'frozen' in ln and last_change is not None:
            lat=(t-last_change).total_seconds(); break
        m=HB.search(ln)
        if m and 'poll' in ln:
            hb=int(m.group(1))
            if hb!=last_hb: last_change=t; last_hb=hb
    rows.append((tn,lat))
with open(f"{OUT}/latency_precise.csv","w",newline="") as fo:
    w=csv.writer(fo); w.writerow(["trial","latency_s"]); [w.writerow([t,'NA' if l is None else round(l,4)]) for t,l in rows]
v=[l for _,l in rows if l is not None]
print(f"\nalarmed {len(v)}/{len(rows)} trials")
if len(v)>1:
    m=s.mean(v); sd=s.stdev(v); h=2.045*sd/math.sqrt(len(v))  # t(0.975, df~29)
    print(f"latency_s mean={m:.4f} sd={sd:.4f} n={len(v)} min={min(v):.4f} max={max(v):.4f} 95%CI~[{m-h:.4f},{m+h:.4f}]")
PY
