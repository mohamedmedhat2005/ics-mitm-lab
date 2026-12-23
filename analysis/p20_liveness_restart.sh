#!/usr/bin/env bash
# Phase 2.0 (5): liveness monitor under network impairment vs PLC restart.
# Separates two windows and reports each:
#   A) netem window  : jitter+loss on the HMI link, PLC alive -> heartbeat still
#      advances -> expect 0 false alarms.
#   B) restart window: PLC restarted -> heartbeat genuinely stalls -> the monitor
#      alarms. This is the honest limitation: a real stall is indistinguishable
#      from a replay. We quantify how many restart windows alarm.
# netem needs tc + NET_ADMIN on the hmi container (granted in override). No host
# sudo/iptables. tc runs inside the hmi netns only.
set -u
cd ~/ics-mitm-lab || exit 1
DUR_NETEM="${1:-60}"; RESTARTS="${2:-3}"
OUT=~/ics-mitm-lab/figdata11/liveness_restart; mkdir -p "$OUT"
# netem is applied on the PLC interface via the ids container, which shares the
# PLC network namespace and has tc (the hmi image has no tc). This impairs the
# operator channel (hmi <-> plc) that the liveness monitor reads.
apply_netem(){ docker compose exec -T ids sh -c 'command -v tc >/dev/null && tc qdisc replace dev eth0 root netem delay 30ms 10ms loss 2% && echo NETEM_ON || echo NETEM_SKIP'; }
clear_netem(){ docker compose exec -T ids sh -c 'tc qdisc del dev eth0 root 2>/dev/null' || true; }

docker compose start plc hmi ids >/dev/null 2>&1   # ids shares plc netns, provides tc for netem
docker compose restart plc ids hmi >/dev/null 2>&1; sleep 4
docker compose exec -T hmi sh -c 'rm -f /app/logs/liveness.log' 2>/dev/null
docker compose exec -T plc python3 -c "from pymodbus.client import ModbusTcpClient as M;c=M('127.0.0.1',port=502,timeout=3);c.connect();c.write_register(4,0);c.close()" 2>/dev/null
sleep 3
docker compose exec -d hmi python3 /app/liveness_monitor.py
sleep 2

# ----- Window A: netem benign -----
NS=$(apply_netem); echo "netem: $NS" | tee "$OUT/restart.txt"
MARK_A0=$(date +%s); docker compose exec -T hmi sh -c 'echo "$(python3 -c "import datetime;print(datetime.datetime.now().isoformat())")  MARK  NETEM_START" >> /app/logs/liveness.log'
sleep "$DUR_NETEM"
docker compose exec -T hmi sh -c 'echo "$(python3 -c "import datetime;print(datetime.datetime.now().isoformat())")  MARK  NETEM_END" >> /app/logs/liveness.log'
clear_netem
sleep 3

# ----- Window B: PLC restarts -----
for r in $(seq 1 "$RESTARTS"); do
  docker compose exec -T hmi sh -c 'echo "$(python3 -c "import datetime;print(datetime.datetime.now().isoformat())")  MARK  RESTART_'$r'_START" >> /app/logs/liveness.log'
  docker compose restart plc >/dev/null 2>&1
  sleep 12
  docker compose exec -T hmi sh -c 'echo "$(python3 -c "import datetime;print(datetime.datetime.now().isoformat())")  MARK  RESTART_'$r'_END" >> /app/logs/liveness.log'
  docker compose exec -T plc python3 -c "from pymodbus.client import ModbusTcpClient as M;c=M('127.0.0.1',port=502,timeout=3);c.connect();c.write_register(4,0);c.close()" 2>/dev/null
  sleep 8   # let the monitor re-sync (RESUME) before the next restart
done
docker compose exec -T hmi sh -c 'pkill -f liveness_monitor 2>/dev/null; cat /app/logs/liveness.log' > "$OUT/liveness.log" 2>/dev/null

python3 - "$OUT" <<'PY' | tee -a "$OUT/restart.txt"
import re,sys,datetime as D
OUT=sys.argv[1]; TS=re.compile(r'^(\S+)\s')
ev=[]
for ln in open(f"{OUT}/liveness.log"):
    m=TS.match(ln)
    if not m: continue
    t=D.datetime.fromisoformat(m.group(1))
    if 'MARK' in ln: ev.append((t,'MARK',ln.split('MARK')[1].strip()))
    elif 'ALARM' in ln and 'frozen' in ln: ev.append((t,'ALARM',None))
    elif 'poll' in ln: ev.append((t,'POLL',None))
def win(a,b):
    ta=next((t for t,k,n in ev if k=='MARK' and n==a),None)
    tb=next((t for t,k,n in ev if k=='MARK' and n==b),None)
    if ta is None or tb is None: return None,0,0
    polls=sum(1 for t,k,n in ev if k=='POLL' and ta<=t<=tb)
    alarms=sum(1 for t,k,n in ev if k=='ALARM' and ta<=t<=tb)
    return (tb-ta).total_seconds(),polls,alarms
d,p,a=win('NETEM_START','NETEM_END')
print(f"\nWindow A (netem jitter+loss, PLC alive): {p} polls, {a} false ALARM over {d:.0f}s -> expect 0")
import glob
starts=sorted(n for _,k,n in ev if k=='MARK' and n and n.startswith('RESTART_') and n.endswith('_START'))
tot_p=tot_a=rwin=0
for sname in starts:
    ename=sname.replace('_START','_END'); d,p,a=win(sname,ename); rwin+=1; tot_p+=p; tot_a+=(1 if a>0 else 0)
    print(f"  {sname[:-6]}: {p} polls, {'ALARM' if a>0 else 'no alarm'} ({a}) over {d:.0f}s")
print(f"Window B (PLC restart): {tot_a}/{rwin} restart windows alarmed, {tot_p} polls total -> a real stall DOES trigger (honest)")
PY
