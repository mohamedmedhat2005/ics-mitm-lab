#!/usr/bin/env bash
# Phase 2.0 (2): liveness fail-open finding + fix, before/after.
# Two outage scenarios, each run with the monitor in ORIGINAL (LIVENESS_FIX=0)
# and FAIL-CLOSED (LIVENESS_FIX=1) mode:
#   D) drop-all-responses : `docker compose pause plc` freezes the PLC so every
#      read times out (heartbeat NOT reset) -- emulates an attacker dropping all
#      responses. `unpause` restores it.
#   R) plc restart        : `docker compose restart plc` (heartbeat resets).
# A result = how many ALARM lines fire inside the outage window. Expected:
#   original -> 0 alarms in D (fail-open weakness); fix -> alarms in D.
# Isolated lab only. pause/restart affect only the plc container; no host sudo.
set -u
cd ~/ics-mitm-lab || exit 1
REP="${1:-5}"
OUT=~/ics-mitm-lab/figdata11/liveness_failopen; rm -rf "$OUT"; mkdir -p "$OUT"
reset_latch(){ docker compose exec -T plc python3 -c "from pymodbus.client import ModbusTcpClient as M;c=M('127.0.0.1',port=502,timeout=3);c.connect();c.write_register(4,0);c.close()" 2>/dev/null; }
mark(){ docker compose exec -T hmi sh -c 'echo "$(python3 -c "import datetime;print(datetime.datetime.now().isoformat())")  MARK  '"$1"'" >> /app/logs/liveness.log'; }

one(){ # $1=mode(0/1) $2=scenario(D/R) $3=rep
  local FIX="$1" SC="$2" R="$3" tag="fix${1}_${2}_${3}"
  docker compose start plc hmi >/dev/null 2>&1
  docker compose restart plc hmi >/dev/null 2>&1
  docker compose exec -T hmi sh -c 'rm -f /app/logs/liveness.log' 2>/dev/null
  reset_latch; sleep 4
  docker compose exec -d -e LIVENESS_FIX="$FIX" hmi python3 /app/liveness_monitor.py
  sleep 6                                   # baseline: heartbeat advancing
  mark "OUT_START"
  if [ "$SC" = D ]; then
    docker compose pause plc >/dev/null 2>&1; sleep 10; docker compose unpause plc >/dev/null 2>&1
  else
    docker compose restart plc >/dev/null 2>&1; sleep 12
  fi
  mark "OUT_END"
  sleep 4
  docker compose exec -T hmi sh -c 'cat /app/logs/liveness.log' > "$OUT/$tag.log" 2>/dev/null
  docker compose restart hmi >/dev/null 2>&1   # stop the monitor (no pkill in hmi image)
  reset_latch
}

for FIX in 0 1; do for SC in D R; do for r in $(seq 1 "$REP"); do
  one "$FIX" "$SC" "$r"; echo "done fix$FIX $SC rep$r"
done; done; done

python3 - "$OUT" <<'PY'
import glob,re,sys,csv,datetime as D
OUT=sys.argv[1]; TS=re.compile(r'^(\S+)\s')
def win_alarms(f):
    s=e=None; al=0; polls=0
    for ln in open(f):
        m=TS.match(ln)
        if not m: continue
        t=D.datetime.fromisoformat(m.group(1))
        if 'OUT_START' in ln: s=t
        elif 'OUT_END' in ln: e=t
        elif s is not None and e is None:
            if 'ALARM' in ln: al+=1
            if 'poll' in ln: polls+=1
    return al,polls
agg={}
rows=[]
for f in sorted(glob.glob(f"{OUT}/fix*_*.log")):
    tag=re.search(r'(fix\d_[DR])_(\d+)\.log',f)
    key=tag.group(1); al,polls=win_alarms(f)
    rows.append((f.split('/')[-1],al,polls))
    agg.setdefault(key,[0,0]); agg[key][0]+= (1 if al>0 else 0); agg[key][1]+=1
with open(f"{OUT}/summary.csv","w",newline="") as fo:
    w=csv.writer(fo); w.writerow(["file","alarms_in_window","polls_in_window"]); w.writerows(rows)
print("\nLIVENESS fail-open before/after (reps that alarmed in the outage window):")
lab={'fix0_D':'ORIGINAL + drop-all','fix1_D':'FIX + drop-all','fix0_R':'ORIGINAL + restart','fix1_R':'FIX + restart'}
for k in ('fix0_D','fix1_D','fix0_R','fix1_R'):
    if k in agg: print(f"  {lab[k]:24s}: {agg[k][0]}/{agg[k][1]} reps alarmed")
PY
