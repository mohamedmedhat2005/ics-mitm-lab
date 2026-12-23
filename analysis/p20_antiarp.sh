#!/usr/bin/env bash
# Phase 2.0 (2), FIXED: anti-ARP. The attacker image has no pkill, so the ARP
# spoof is stopped with `docker compose restart attacker` (reliable), and the
# HMI ARP cache is cleared by restarting hmi each trial. Benign samples run
# FIRST, on a pristine table, before any poison exists. Detection latency =
# T(first ALARM after mark) - T(mark), from the monitor's own ISO timestamps.
# Isolated lab only. No host sudo/iptables.
set -u
cd ~/ics-mitm-lab || exit 1
NATK="${1:-30}"; NBEN="${2:-40}"
OUT=~/ics-mitm-lab/figdata11/antiarp; rm -rf "$OUT"; mkdir -p "$OUT"
AARP=/app/defense/anti_arp.py

start_mon(){ docker compose exec -T hmi sh -c 'rm -f /app/logs/antiarp.log' 2>/dev/null
             docker compose exec -d hmi sh -c "python3 $AARP >> /app/logs/antiarp.log 2>&1"; }
arp_clean(){ # 0 if no MAC shared by two IPs (no residual poison), else 1
  docker compose exec -T hmi sh -c 'awk "NR>1&&\$4!=\"00:00:00:00:00:00\"{print \$4}" /proc/net/arp | sort | uniq -d | grep -q . && echo DIRTY || echo CLEAN' 2>/dev/null; }

# ---------- benign first (pristine) ----------
echo "sample,false_alarms" > "$OUT/benign.csv"
docker compose restart attacker hmi plc >/dev/null 2>&1; sleep 6
for i in $(seq 1 "$NBEN"); do
  docker compose restart hmi >/dev/null 2>&1; sleep 4
  start_mon; sleep 8
  A=$(docker compose exec -T hmi sh -c 'grep -c ALARM /app/logs/antiarp.log 2>/dev/null' | tr -dc 0-9); A=${A:-0}
  docker compose exec -T hmi sh -c 'cat /app/logs/antiarp.log' > "$OUT/benign_$i.log" 2>/dev/null
  echo "$i,$A" | tee -a "$OUT/benign.csv"
done

# ---------- attack trials ----------
for i in $(seq 1 "$NATK"); do
  docker compose restart attacker hmi plc >/dev/null 2>&1; sleep 6   # stop any spoof, clear ARP
  for _ in 1 2 3; do [ "$(arp_clean)" = CLEAN ] && break; docker compose restart hmi >/dev/null 2>&1; sleep 4; done
  start_mon; sleep 3                       # baseline on the clean table
  docker compose exec -T hmi sh -c 'echo "$(python3 -c "import datetime;print(datetime.datetime.now().isoformat())")  MARK  SPOOF_START" >> /app/logs/antiarp.log'
  docker compose exec -d attacker sh -c 'python3 /app/attacker/arp_spoof.py > /app/logs/arp.log 2>&1'
  sleep 8
  docker compose restart attacker >/dev/null 2>&1    # stop the spoof (no pkill in image)
  docker compose exec -T hmi sh -c 'cat /app/logs/antiarp.log' > "$OUT/attack_$i.log" 2>/dev/null
done
docker compose restart attacker hmi plc >/dev/null 2>&1

python3 - "$OUT" <<'PY'
import glob,re,sys,csv,datetime as D,statistics as s,math
OUT=sys.argv[1]; TS=re.compile(r'^(\S+)\s')
lat=[]; det=0; tot=0; rows=[]
for f in sorted(glob.glob(f"{OUT}/attack_*.log"),key=lambda p:int(re.search(r'_(\d+)\.log',p).group(1))):
    tn=int(re.search(r'_(\d+)\.log',f).group(1)); tot+=1; mark=None; al=None; pre=False
    for ln in open(f):
        m=TS.match(ln)
        if not m: continue
        t=D.datetime.fromisoformat(m.group(1))
        if 'SPOOF_START' in ln: mark=t
        elif 'ALARM' in ln:
            if mark is None: pre=True
            elif al is None: al=(t-mark).total_seconds()
    if al is not None: det+=1; lat.append(al)
    rows.append((tn,al,pre))
with open(f"{OUT}/attack_latency.csv","w",newline="") as fo:
    w=csv.writer(fo); w.writerow(["trial","latency_s","alarm_before_mark"])
    [w.writerow([t,'NA' if l is None else round(l,4),int(p)]) for t,l,p in rows]
ben=[int(x['false_alarms']) for x in csv.DictReader(open(f"{OUT}/benign.csv"))]
pre_n=sum(1 for *_,p in rows if p)
print(f"\nANTI-ARP detection: {det}/{tot} (alarmed after mark); {pre_n} trials alarmed before mark (residual-check)")
if lat:
    m=s.mean(lat); sd=s.stdev(lat) if len(lat)>1 else 0; h=(2.045*sd/math.sqrt(len(lat))) if len(lat)>1 else 0
    print(f"latency_s mean={m:.4f} sd={sd:.4f} n={len(lat)} min={min(lat):.4f} max={max(lat):.4f} 95%CI~[{m-h:.4f},{m+h:.4f}]")
print(f"benign false alarms: {sum(1 for b in ben if b>0)}/{len(ben)} samples had >=1 alarm (total {sum(ben)})")
PY
