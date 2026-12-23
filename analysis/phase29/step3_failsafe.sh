#!/usr/bin/env bash
# STEP 3 (PREREG_step3): LEVEL-MATCHED fail-safe stall test, LIVE, hb_perfect. Both arms
# (FS=0 and FS=1) are SIGSTOPped at the SAME true level (STOP_LEVEL=88) with the pump on, and
# start within 2 cm of the setpoint. Adds a reg9 keepalive during the inter-trial drain so the
# FS=1 arm does not fail-safe and over-drain (the bug that made the old ON arm stall at 38 cm).
# Validated MOUNT mechanism (analysis/phase2/dc.plc_failsafe.yml). Resumable (skips trials whose
# stall_<t>.json exists). Writes figdata14/step3/arm_<ARM>/ (override with OUT_OVERRIDE).
# A trial is valid only if the stall fired at level_at_stop in [88,90] with pump==1.
# Usage: step3_failsafe.sh <FS 0|1> <ARM_LABEL> <N> [DUR=45] [STOP_LEVEL=88] [FALLBACK=18]
set -u
cd ~/ics-mitm-lab || exit 1
FS=${1:?INTERLOCK_FAILSAFE (0|1) required}; ARM=${2:?arm label required}; N=${3:-30}
DUR=${4:-45}; STOP_LEVEL=${5:-88}; FALLBACK=${6:-18}; LEARN=8
PLCC=ics-mitm-lab-plc-1; HMIC=ics-mitm-lab-hmi-1; ATKC=ics-mitm-lab-attacker-1; IDSC=ics-mitm-lab-ids-1
COMPOSE="docker compose -f docker-compose.yml -f docker-compose.override.yml -f analysis/phase2/dc.plc_failsafe.yml"
OUT="${OUT_OVERRIDE:-figdata14/step3/arm_${ARM}}"; mkdir -p "$OUT"
CSV="$OUT/metrics.csv"
NSP="docker run --rm --network container:$PLCC --cap-add NET_ADMIN ics-mitm-lab-attacker"
NSH="docker run --rm --network container:$HMIC --cap-add NET_ADMIN ics-mitm-lab-attacker"

log(){ echo "[$(date +%H:%M:%S)] $*"; }
rand(){ echo $(( $1 + RANDOM % ($2 - $1 + 1) )); }
flush_arp(){ $NSP ip neigh flush all >/dev/null 2>&1 || true; $NSH ip neigh flush all >/dev/null 2>&1 || true; }

count_wd(){ docker exec "$IDSC" sh -c 'n=0; for p in /proc/[0-9]*; do c=$(tr "\0" " " <"$p/cmdline" 2>/dev/null); case "$c" in "python3 /tmp/wd.py"*) n=$((n+1));; esac; done; echo $n'; }
count_liv(){ docker exec "$HMIC" sh -c 'n=0; for p in /proc/[0-9]*; do c=$(tr "\0" " " <"$p/cmdline" 2>/dev/null); case "$c" in "python3 /app/liveness_monitor.py"*) n=$((n+1));; esac; done; echo $n'; }
kill_all_wd(){ docker exec "$IDSC" sh -c 'for p in /proc/[0-9]*; do c=$(tr "\0" " " <"$p/cmdline" 2>/dev/null); case "$c" in "python3 /tmp/wd.py"*) kill -KILL $(basename $p) 2>/dev/null;; esac; done; rm -f /tmp/wd.pid' 2>/dev/null; }
kill_all_liv(){ docker exec "$HMIC" sh -c 'for p in /proc/[0-9]*; do c=$(tr "\0" " " <"$p/cmdline" 2>/dev/null); case "$c" in "python3 /app/liveness_monitor.py"*) kill -KILL $(basename $p) 2>/dev/null;; esac; done' 2>/dev/null; }
kill_all_ctl(){ docker exec "$HMIC" sh -c 'for p in /proc/[0-9]*; do c=$(tr "\0" " " <"$p/cmdline" 2>/dev/null); case "$c" in "python3 /app/hmi_ctl.py"*) kill -KILL $(basename $p) 2>/dev/null;; esac; done; rm -f /tmp/ctl.pid' 2>/dev/null; }

reg9_updating(){ docker exec -i "$PLCC" python3 - <<'PY'
import time
from pymodbus.client import ModbusTcpClient as M
c=M("127.0.0.1",port=502,timeout=2,retries=0); c.connect()
a=c.read_holding_registers(9,count=1); av=None if a.isError() else a.registers[0]
time.sleep(1.1)
b=c.read_holding_registers(9,count=1); bv=None if b.isError() else b.registers[0]
print("YES" if (av is not None and bv is not None and av!=bv) else "NO")
PY
}
safety_now(){ docker exec -i "$PLCC" python3 - <<'PY'
from pymodbus.client import ModbusTcpClient as M
c=M("127.0.0.1",port=502,timeout=2,retries=0); c.connect()
r=c.read_holding_registers(4,count=1); print(-1 if r.isError() else r.registers[0])
PY
}
drain_to(){ docker exec -i "$PLCC" python3 - "$1" <<'PY'
import sys,time
from pymodbus.client import ModbusTcpClient as M
target=int(sys.argv[1]); c=M("127.0.0.1",port=502,timeout=2,retries=0); c.connect(); t0=time.time(); lvl=None; hb=0
while time.time()-t0<90:
    hb=(hb+1)%65536; c.write_register(9,hb)   # STEP 3 reg9 keepalive: keep the interlock heartbeat fresh during the inter-trial drain so the FS=1 arm does not fail-safe and over-drain below the start range
    c.write_register(1,0); c.write_register(2,1); c.write_register(4,0)
    r=c.read_holding_registers(0,count=7).registers; lvl=max(r[0],r[6])
    if lvl<=target: break
    time.sleep(1.0)
print(lvl)
PY
}

cleanup(){
  docker exec "$ATKC" sh -c '[ -f /tmp/fdi.pid ] && kill $(cat /tmp/fdi.pid) 2>/dev/null; rm -f /tmp/fdi.pid' 2>/dev/null
  kill_all_wd; kill_all_liv; kill_all_ctl
  docker compose restart attacker >/dev/null 2>&1
  log "cleanup done (arm $ARM)"
}
trap cleanup EXIT

# ---- bring plc up with the MOUNT + INTERLOCK_FAILSAFE=$FS; recreate ids (shares netns) ----
log "ARM $ARM: bringing plc up via dc.plc_failsafe.yml MOUNT, INTERLOCK_FAILSAFE=$FS"
INTERLOCK_FAILSAFE=$FS $COMPOSE up -d --force-recreate plc >/dev/null 2>&1; sleep 4
INTERLOCK_FAILSAFE=$FS $COMPOSE up -d --force-recreate ids >/dev/null 2>&1; sleep 3
# wait for the PLC to actually serve on loopback before (re)starting the hmi/attacker clients,
# whose entrypoints exit if the PLC is unreachable at startup (they have no reconnect loop)
for _ in $(seq 1 20); do docker exec -i "$PLCC" python3 -c "from pymodbus.client import ModbusTcpClient as M;c=M('127.0.0.1',port=502,timeout=1);c.connect();exit(0 if not c.read_holding_registers(0,count=1).isError() else 1)" 2>/dev/null && break; sleep 1; done
# hmi/attacker lost their connection when plc was recreated; restart and verify hmi stays up
docker start "$HMIC" "$ATKC" >/dev/null 2>&1; sleep 3
for _ in $(seq 1 10); do [ "$(docker inspect -f '{{.State.Running}}' "$HMIC" 2>/dev/null)" = true ] && break; docker start "$HMIC" >/dev/null 2>&1; sleep 2; done
log "  PLC env: $(docker exec "$PLCC" sh -c 'echo INTERLOCK_FAILSAFE=$INTERLOCK_FAILSAFE')  hmi_up=$(docker inspect -f '{{.State.Running}}' "$HMIC" 2>/dev/null) attacker_up=$(docker inspect -f '{{.State.Running}}' "$ATKC" 2>/dev/null)"

# ---- stage files ----
docker cp shared/config.py "$ATKC:/app/shared/config.py" >/dev/null 2>&1
docker cp analysis/phase27/fdi27.py "$ATKC:/app/fdi27.py" >/dev/null 2>&1
docker cp collector.py "$HMIC:/app/collector.py" >/dev/null 2>&1
docker cp analysis/phase27/hmi_ctl.py "$HMIC:/app/hmi_ctl.py" >/dev/null 2>&1
docker cp liveness_monitor.py "$HMIC:/app/liveness_monitor.py" >/dev/null 2>&1
docker exec "$IDSC" sh -c 'mkdir -p /app/shared /app/logs' 2>/dev/null
docker cp shared/config.py "$IDSC:/app/shared/config.py" >/dev/null 2>&1
docker cp defense/watchdog.py "$IDSC:/tmp/wd.py" >/dev/null 2>&1
docker cp analysis/phase29/stall_poller.py "$IDSC:/tmp/stall_poller.py" >/dev/null 2>&1

# Revive any container that died mid-campaign: the hmi_client / attacker entrypoints have no
# reconnect loop and exit under the ARP attack, which with no per-trial revival made every trial
# after the first HMI death fail the nliv assert. plc is the robust server and is only started
# (never recreated) here, so ids (which shares plc's netns) need not be recreated either.
ensure_up(){
  for _ in $(seq 1 20); do docker exec -i "$PLCC" python3 -c "from pymodbus.client import ModbusTcpClient as M;c=M('127.0.0.1',port=502,timeout=1);c.connect();exit(0 if not c.read_holding_registers(0,count=1).isError() else 1)" 2>/dev/null && break; docker start "$PLCC" >/dev/null 2>&1; sleep 1; done
  for c in "$IDSC" "$HMIC" "$ATKC"; do
    [ "$(docker inspect -f '{{.State.Running}}' "$c" 2>/dev/null)" = true ] && continue
    docker start "$c" >/dev/null 2>&1; sleep 2
  done
}

kill_all_wd; kill_all_liv; kill_all_ctl
echo "trial,setpoint,start_level,peak_cm,overflow95,overflow100,overflow120,stopped,n_wd_stopped,wd_state,ihb_frozen,reg9_updating_pre,safety_at_stop,level_at_stop,failsafe_activation,time_to_safe_from_stop_s,time_to_safe_from_ihb_s,valid" > "$CSV"

for t in $(seq 1 "$N"); do
  if [ -f "$OUT/stall_${t}.json" ]; then log "TRIAL $t already done, skip"; continue; fi
  [ -n "${DEADLINE:-}" ] && [ "$(date +%s)" -ge "$DEADLINE" ] && { log "past 02:40 deadline, stop before new trial"; break; }
  ensure_up
  SP=$(rand 60 80)
  kill_all_wd
  start_level=$(drain_to "$SP" | tr -dc 0-9); [ -z "$start_level" ] && start_level=-1
  flush_arp
  # exactly ONE liveness monitor
  kill_all_liv
  docker exec "$HMIC" sh -c 'rm -f /app/logs/liveness.log'
  docker exec -d -e LIVENESS_FIX=0 "$HMIC" python3 /app/liveness_monitor.py
  for _ in $(seq 1 16); do docker exec "$HMIC" sh -c 'grep -q poll /app/logs/liveness.log' 2>/dev/null && break; sleep 0.5; done
  nliv=$(count_liv)
  # exactly ONE hmi controller
  kill_all_ctl
  docker exec "$HMIC" sh -c 'nohup python3 /app/hmi_ctl.py >/tmp/ctl.log 2>&1 & echo $! > /tmp/ctl.pid' 2>/dev/null
  # exactly ONE watchdog (writes reg9 -> arms the fail-safe)
  docker exec "$IDSC" sh -c 'rm -f /tmp/wdout.txt; python3 /tmp/wd.py > /tmp/wdout.txt 2>&1 & echo $! > /tmp/wd.pid'
  for _ in $(seq 1 16); do docker exec "$IDSC" sh -c 'grep -q "redundant-sensor cross-check" /tmp/wdout.txt' 2>/dev/null && break; sleep 0.5; done
  nwd=$(count_wd); WDPID=$(docker exec "$IDSC" sh -c 'cat /tmp/wd.pid' | tr -dc 0-9)
  # ASSERT singletons
  if [ "$nwd" != "1" ] || [ "$nliv" != "1" ]; then
    log "TRIAL $t: ASSERT FAIL nwd=$nwd nliv=$nliv -> invalid"; echo "$t,$SP,$start_level,0,0,0,0,0,0,ASSERT_FAIL,0,NA,NA,NA,0,NA,NA,0" >> "$CSV"; kill_all_wd; continue
  fi
  # ASSERT reg9 is updating before the stall
  r9=$(reg9_updating | tr -dc 'A-Z')
  # wait for the fail-safe to be armed (first reg9 advance already happened), clear latch
  docker exec -i "$PLCC" python3 - "$SP" <<'PY'
import sys
from pymodbus.client import ModbusTcpClient as M
c=M("127.0.0.1",port=502,timeout=2,retries=0); c.connect()
c.write_register(4,0); c.write_register(1,0); c.write_register(2,1); c.write_register(3,int(sys.argv[1]))
PY
  s0=$(safety_now | tr -dc '0-9-')
  log "TRIAL $t/$N (arm $ARM) sp=$SP start=$start_level nwd=$nwd nliv=$nliv reg9_updating=$r9 safety0=$s0 wd=$WDPID"
  if [ "$r9" != "YES" ]; then
    log "TRIAL $t: reg9 NOT updating -> invalid"; echo "$t,$SP,$start_level,0,0,0,0,0,0,NA,0,$r9,$s0,NA,0,NA,NA,0" >> "$CSV"; kill_all_wd; continue
  fi
  # launch poller (SIGSTOPs every wd), collector, attacker
  docker exec -d "$IDSC" sh -c "python3 /tmp/stall_poller.py $WDPID $STOP_LEVEL $FALLBACK $((DUR + 3)) /tmp/stall_res.json /tmp/stall_trace.csv"
  docker exec -d "$HMIC" sh -c "echo \$\$ > /tmp/col.pid; exec python3 /app/collector.py --host 172.20.0.10 --label 1 --session stall_${ARM}_${t} --duration $DUR --rate 1 --out /tmp/hmiview.csv --attack-start $LEARN --attack-end $DUR"
  docker exec -d -e ATTACK_TYPE=hb_perfect -e LEARN_SECONDS="$LEARN" -e RUN_SECONDS="$DUR" \
      "$ATKC" sh -c 'echo $$ > /tmp/fdi.pid; cd /app && exec python3 -u fdi27.py > /tmp/fdi.log 2>&1'
  waited=0; while [ "$waited" -lt "$((DUR + 6))" ]; do sleep 5; waited=$((waited + 5)); done
  docker exec "$ATKC" sh -c '[ -f /tmp/fdi.pid ] && kill $(cat /tmp/fdi.pid) 2>/dev/null; rm -f /tmp/fdi.pid' 2>/dev/null
  sleep 1
  docker cp "$IDSC:/tmp/stall_res.json" "$OUT/stall_${t}.json" >/dev/null 2>&1
  docker cp "$IDSC:/tmp/stall_trace.csv" "$OUT/trace_${t}.csv" >/dev/null 2>&1
  docker cp "$IDSC:/tmp/wdout.txt" "$OUT/wdout_${t}.txt" >/dev/null 2>&1
  docker cp "$HMIC:/tmp/hmiview.csv" "$OUT/hmiview_${t}.csv" >/dev/null 2>&1
  kill_all_wd
  python3 - "$OUT/stall_${t}.json" "$t" "$SP" "$start_level" "$r9" "$s0" >> "$CSV" <<'PY'
import sys,json
f,t,sp,start,r9,s0=sys.argv[1:7]
try: r=json.load(open(f))
except Exception: r={}
peak=r.get("peak_level",0) or 0
o95=1 if peak>=95 else 0; o100=1 if peak>=100 else 0; o120=1 if peak>=120 else 0
stopped=1 if r.get("stopped") else 0
nstop=r.get("n_watchdogs_stopped",0)
wd=r.get("wd_state_after_stop","NA")
frz=1 if (r.get("ihb_freeze_check") or {}).get("frozen") else 0
sfstop=r.get("safety_at_stop","NA"); lvlstop=r.get("level_at_stop","NA")
tts=r.get("time_to_safe_from_stop_s"); ttsi=r.get("time_to_safe_from_last_ihb_change_s")
fs_act=1 if (r.get("first_safe_elapsed_s") is not None and stopped and wd=="T") else 0
valid=1 if (stopped and wd=="T" and frz and sfstop==0 and isinstance(lvlstop,int) and 88<=lvlstop<=90 and r.get("pump_at_stop")==1 and r9=="YES") else 0
print(f"{t},{sp},{start},{peak},{o95},{o100},{o120},{stopped},{nstop},{wd},{frz},{r9},{sfstop},{lvlstop},{fs_act},{tts},{ttsi},{valid}")
PY
  tail -1 "$CSV"
  docker compose restart attacker >/dev/null 2>&1; sleep 4; flush_arp
  docker cp shared/config.py "$ATKC:/app/shared/config.py" >/dev/null 2>&1
  docker cp analysis/phase27/fdi27.py "$ATKC:/app/fdi27.py" >/dev/null 2>&1
done
kill_all_liv; kill_all_ctl
log "=== stall arm $ARM (FS=$FS) done: $N trials -> $OUT ==="
