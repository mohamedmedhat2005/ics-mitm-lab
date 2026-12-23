#!/usr/bin/env bash
# Phase 2.0 (2c): liveness fail-open before/after, monitor hosted in a container
# that SURVIVES a total PLC outage. The hmi container's main process is
# hmi_client.py, which has no error handling and crashes under a full
# response-drop, taking any exec'd monitor and its log with it (a separate,
# recorded observation). So for this test the monitor runs in the attacker
# container (PID 1 = sleep infinity; it reads the PLC at 172.20.0.10 over the
# same operator channel). Drop-all is netem loss 100% on the PLC interface via
# ids (NET_ADMIN). PLC stays alive -> heartbeat advances internally.
#   ORIGINAL (LIVENESS_FIX=0): read failures skip the stall check -> fail-open.
#   FIX      (LIVENESS_FIX=1): independent freshness thread -> fail-closed.
set -u
cd ~/ics-mitm-lab || exit 1
REP="${1:-5}"
OUT=~/ics-mitm-lab/figdata11/failopen_n30; rm -rf "$OUT"; mkdir -p "$OUT"
MON=/app/liveness_monitor.py
drop_on(){  docker compose exec -T ids sh -c 'tc qdisc replace dev eth0 root netem loss 100%' 2>&1; }
drop_off(){ docker compose exec -T ids sh -c 'tc qdisc del dev eth0 root 2>/dev/null' || true; }
mark(){ docker compose exec -T attacker sh -c 'echo "$(python3 -c "import datetime;print(datetime.datetime.now().isoformat())")  MARK  '"$1"'" >> /app/logs/liveness.log'; }

docker compose up -d ids attacker plc >/dev/null 2>&1; sleep 4
drop_off >/dev/null 2>&1
# the attacker image does not ship the current monitor; copy it in.
docker compose cp ./liveness_monitor.py attacker:/app/liveness_monitor.py >/dev/null 2>&1
echo "monitor present in attacker: $(docker compose exec -T attacker sh -c 'test -f /app/liveness_monitor.py && echo yes || echo no')" | tee "$OUT/setup.txt"

one(){ # $1=FIX $2=rep
  local FIX="$1" R="$2" tag="fix${1}_DROP_${2}"
  drop_off >/dev/null 2>&1
  docker compose exec -T attacker sh -c 'rm -f /app/logs/liveness.log; kill $(pgrep -f liveness_monitor) 2>/dev/null; true' >/dev/null 2>&1
  # attacker image has no pkill; stop any old monitor by restarting attacker
  docker compose restart attacker >/dev/null 2>&1; sleep 3
  docker compose exec -T attacker sh -c 'rm -f /app/logs/liveness.log' 2>/dev/null
  docker compose exec -d -e LIVENESS_FIX="$FIX" attacker python3 "$MON"
  sleep 6
  mark "OUT_START"
  drop_on >/dev/null 2>&1; sleep 10; drop_off >/dev/null 2>&1
  mark "OUT_END"
  sleep 5
  docker compose exec -T attacker sh -c 'cat /app/logs/liveness.log' > "$OUT/$tag.log" 2>/dev/null
}

for FIX in 0 1; do for r in $(seq 1 "$REP"); do one "$FIX" "$r"; echo "done fix$FIX rep$r"; done; done
docker compose restart attacker >/dev/null 2>&1

python3 - "$OUT" <<'PY' | tee "$OUT/summary.txt"
import glob,re,sys,csv,datetime as D,statistics as st
OUT=sys.argv[1]; TS=re.compile(r'^(\S+)\s')
def analyze(f):
    s=e=None; al=0; ok=0; rf=0; fa=None
    for ln in open(f):
        m=TS.match(ln)
        if not m: continue
        t=D.datetime.fromisoformat(m.group(1))
        if 'OUT_START' in ln: s=t
        elif 'OUT_END' in ln: e=t
        elif s is not None and e is None:
            if 'ALARM' in ln:
                al+=1
                if fa is None: fa=(t-s).total_seconds()
            if 'READ_FAIL' in ln: rf+=1
            elif 'poll' in ln: ok+=1
    return al,ok,rf,fa
agg={}; rows=[]
for f in sorted(glob.glob(f"{OUT}/fix*_DROP_*.log")):
    key=re.search(r'(fix\d)_DROP',f).group(1)
    al,ok,rf,fa=analyze(f); rows.append((f.split('/')[-1],al,ok,rf,'' if fa is None else round(fa,2)))
    agg.setdefault(key,[0,0,[]]); agg[key][0]+=(1 if al>0 else 0); agg[key][1]+=1
    if fa is not None: agg[key][2].append(fa)
with open(f"{OUT}/summary.csv","w",newline="") as fo:
    w=csv.writer(fo); w.writerow(["file","alarms","ok_polls","read_fail_polls","first_alarm_s"]); w.writerows(rows)
print("\nLIVENESS fail-open before/after (drop-all = netem loss 100%, monitor in surviving container):")
for k,lab in (("fix0","ORIGINAL (fail-open)"),("fix1","FIX (fail-closed)")):
    if k in agg:
        fa=agg[k][2]; m=(f"{st.mean(fa):.2f}s" if fa else "-")
        print(f"  {lab:22s}: {agg[k][0]}/{agg[k][1]} reps alarmed in outage  (mean first-alarm {m})")
PY
