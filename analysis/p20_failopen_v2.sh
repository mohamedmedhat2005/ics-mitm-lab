#!/usr/bin/env bash
# Phase 2.0 (2b): liveness fail-open before/after, proper drop-all emulation.
# A pause of the PLC makes the client's read BLOCK (no quick timeout), so it does
# not exercise the monitor. A response-dropping attacker is emulated at the
# network layer with `netem loss 100%` on the PLC interface via ids (NET_ADMIN):
# requests go out, no response returns, each read times out (2 s) and returns an
# error -- exactly the condition the fix must catch. The PLC stays alive, so its
# heartbeat keeps advancing internally; the ORIGINAL monitor sees nothing (reads
# fail, stall check skipped -> fail-open), the FIX alarms (fail-closed).
# Run each mode (LIVENESS_FIX=0/1) x scenario (DROP via netem-loss, RESTART).
# Isolated lab; ids applies tc on the shared PLC netns; no host sudo.
set -u
cd ~/ics-mitm-lab || exit 1
REP="${1:-5}"
OUT=~/ics-mitm-lab/figdata11/failopen_v2; rm -rf "$OUT"; mkdir -p "$OUT"
reset_latch(){ docker compose exec -T plc python3 -c "from pymodbus.client import ModbusTcpClient as M;c=M('127.0.0.1',port=502,timeout=3);c.connect();c.write_register(4,0);c.close()" 2>/dev/null; }
mark(){ docker compose exec -T hmi sh -c 'echo "$(python3 -c "import datetime;print(datetime.datetime.now().isoformat())")  MARK  '"$1"'" >> /app/logs/liveness.log'; }
drop_on(){  docker compose exec -T ids sh -c 'tc qdisc replace dev eth0 root netem loss 100%' 2>&1; }
drop_off(){ docker compose exec -T ids sh -c 'tc qdisc del dev eth0 root 2>/dev/null' || true; }

# make sure ids has NET_ADMIN + tc works
docker compose up -d ids >/dev/null 2>&1; sleep 4
echo "tc check: $(docker compose exec -T ids sh -c 'tc qdisc replace dev eth0 root netem loss 100% && tc qdisc show dev eth0 && tc qdisc del dev eth0 root' 2>&1 | tr '\n' ' ')" | tee "$OUT/tc_check.txt"

one(){ # $1=mode(0/1) $2=scenario(DROP/RESTART) $3=rep
  local FIX="$1" SC="$2" R="$3" tag="fix${1}_${2}_${3}"
  docker compose up -d ids >/dev/null 2>&1
  docker compose start plc hmi >/dev/null 2>&1
  docker compose restart hmi >/dev/null 2>&1
  docker compose exec -T hmi sh -c 'rm -f /app/logs/liveness.log' 2>/dev/null
  reset_latch; sleep 4
  docker compose exec -d -e LIVENESS_FIX="$FIX" hmi python3 /app/liveness_monitor.py
  sleep 6
  mark "OUT_START"
  if [ "$SC" = DROP ]; then
    drop_on >/dev/null 2>&1; sleep 10; drop_off >/dev/null 2>&1
  else
    docker compose restart plc >/dev/null 2>&1; sleep 12
    docker compose up -d ids >/dev/null 2>&1   # ids netns followed plc restart
  fi
  mark "OUT_END"
  sleep 5
  docker compose exec -T hmi sh -c 'cat /app/logs/liveness.log' > "$OUT/$tag.log" 2>/dev/null
  docker compose restart hmi >/dev/null 2>&1
  reset_latch
}

for FIX in 0 1; do for SC in DROP RESTART; do for r in $(seq 1 "$REP"); do
  one "$FIX" "$SC" "$r"; echo "done fix$FIX $SC rep$r"
done; done; done

python3 - "$OUT" <<'PY' | tee "$OUT/summary.txt"
import glob,re,sys,csv,datetime as D
OUT=sys.argv[1]; TS=re.compile(r'^(\S+)\s')
def analyze(f):
    s=e=None; al=0; polls=0; rf=0; first_al=None; s_t=None
    for ln in open(f):
        m=TS.match(ln)
        if not m: continue
        t=D.datetime.fromisoformat(m.group(1))
        if 'OUT_START' in ln: s=t; s_t=t
        elif 'OUT_END' in ln: e=t
        elif s is not None and e is None:
            if 'ALARM' in ln:
                al+=1
                if first_al is None: first_al=(t-s_t).total_seconds()
            if 'READ_FAIL' in ln: rf+=1
            elif 'poll' in ln: polls+=1
    return al,polls,rf,first_al
agg={}; rows=[]
for f in sorted(glob.glob(f"{OUT}/fix*_*.log")):
    key=re.search(r'(fix\d_[A-Z]+)_\d+\.log',f).group(1)
    al,polls,rf,fa=analyze(f); rows.append((f.split('/')[-1],al,polls,rf,'' if fa is None else round(fa,2)))
    agg.setdefault(key,[0,0,[]]); agg[key][0]+=(1 if al>0 else 0); agg[key][1]+=1
    if fa is not None: agg[key][2].append(fa)
with open(f"{OUT}/summary.csv","w",newline="") as fo:
    w=csv.writer(fo); w.writerow(["file","alarms","ok_polls","read_fail_polls","first_alarm_s"]); w.writerows(rows)
lab={'fix0_DROP':'ORIGINAL + drop-all(netem100%)','fix1_DROP':'FIX + drop-all(netem100%)',
     'fix0_RESTART':'ORIGINAL + plc-restart','fix1_RESTART':'FIX + plc-restart'}
print("\nLIVENESS fail-open before/after:")
for k in ('fix0_DROP','fix1_DROP','fix0_RESTART','fix1_RESTART'):
    if k in agg:
        import statistics as st
        fa=agg[k][2]; m=(f"{st.mean(fa):.2f}s" if fa else "-")
        print(f"  {lab[k]:32s}: {agg[k][0]}/{agg[k][1]} reps alarmed  (mean first-alarm {m})")
PY
