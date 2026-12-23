#!/usr/bin/env bash
# STEP 3 (PREREG_step3, 2026-12-24 AMENDMENT): LEVEL-MATCHED fail-safe stall test, LIVE,
# hb_perfect. Both arms (FS=0 and FS=1) start at a FIXED 78 cm (within 2 cm) and are SIGSTOPped
# at the SAME true level: the interlock is stopped ONLY when, after attack onset, the level is
# first read in [88,90] cm with pump==1 (stall_poller_window.py; NO timed fallback). If that
# window is not hit within 60 s the trial is INVALID. The inter-trial reset FILLS AND DRAINS to
# 78 cm (level_to) with the reg9 keepalive running and the safety latch released, and confirms
# the level is stable before the trial -- this fixes the run2 drift where the FS=1 arm could not
# refill after a fail-safe drain and the arms were no longer level-matched. ensure_up revives any
# dead container before each trial; an end-of-trial check invalidates a trial whose hmi OR
# attacker container is down at the end. VALIDITY depends only on start level, stall level and
# container state -- NEVER on overflow. Resumable: a VALID trial writes stall_<t>.json (an invalid
# one does not, so it is retried in a later block). Guards: 3 invalid in a row, or >5 invalid in
# the arm, stop the campaign and write the reason to the STATUS file.
# Usage: step3_failsafe.sh <FS 0|1> <ARM_LABEL> <N> [DUR_postobs=35] [STOP_LO=88] [STOP_HI=90]
set -u
cd ~/ics-mitm-lab || exit 1
FS=${1:?INTERLOCK_FAILSAFE (0|1) required}; ARM=${2:?arm label required}; N=${3:-30}
POSTOBS=${4:-35}; STOP_LO=${5:-88}; STOP_HI=${6:-90}; START=78; LEARN=8
STATUSF="${STATUSF:-figdata14/step3/STATUS.md}"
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
# FILL-AND-DRAIN the tank to `target` cm, then hold and confirm stable. reg9 keepalive runs and
# the safety latch is released every loop so the FS=1 arm does not fail-safe during the reset.
# Prints "level,stable" (stable=1 if |level-target|<=tol held for ~2 s with pump+valve off).
level_to(){ docker exec -i "$PLCC" python3 - "$1" <<'PY'
import sys,time
from pymodbus.client import ModbusTcpClient as M
target=int(sys.argv[1]); tol=1
c=M("127.0.0.1",port=502,timeout=2,retries=0); c.connect(); t0=time.time(); hb=0
def rd():
    r=c.read_holding_registers(0,count=7).registers; return max(r[0],r[6])
while time.time()-t0<150:
    hb=(hb+1)%65536; c.write_register(9,hb)      # reg9 keepalive
    c.write_register(4,0)                          # release safety latch
    lvl=rd()
    if lvl>target+tol:                             # too high -> drain
        c.write_register(1,0); c.write_register(2,1)
    elif lvl<target-tol:                           # too low -> fill
        c.write_register(1,1); c.write_register(2,0)
    else:
        break
    time.sleep(0.5)
c.write_register(1,0); c.write_register(2,0)       # hold: pump off, valve off -> level holds
stable=1
for _ in range(4):
    hb=(hb+1)%65536; c.write_register(9,hb); c.write_register(4,0)
    time.sleep(0.5)
    if abs(rd()-target)>tol: stable=0
print(f"{rd()},{stable}")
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
docker cp analysis/phase29/stall_poller_window.py "$IDSC:/tmp/stall_poller_window.py" >/dev/null 2>&1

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
# APPEND to metrics.csv across block invocations (do NOT truncate); write the header only once
[ -f "$CSV" ] || echo "trial,start_cm,start_stable,peak_cm,stopped,n_wd_stopped,wd_state,ihb_frozen,reg9_updating_pre,safety_at_stop,level_at_stop,pump_at_stop,failsafe_activation,time_to_safe_from_stop_s,time_to_safe_from_ihb_s,hmi_end,atk_end,start_ok,stall_ok,container_ok,valid" > "$CSV"

consec_invalid=0
arm_invalid=$(awk -F, 'NR>1 && $NF==0' "$CSV" 2>/dev/null | wc -l)   # invalid rows already logged for this arm
stop_campaign(){ local why="$1"; mkdir -p "$(dirname "$STATUSF")"
  { echo "## STEP 3 arm $ARM STOPPED $(date '+%F %H:%M %Z')"; echo "- reason: $why"; echo "- arm_invalid so far: $arm_invalid, consecutive: $consec_invalid"; } >> "$STATUSF"
  log "GUARD: $why -> stopping arm $ARM"; kill_all_wd; kill_all_liv; kill_all_ctl; exit 7; }
note_invalid(){ consec_invalid=$((consec_invalid+1)); arm_invalid=$((arm_invalid+1))
  log "TRIAL invalid (consec=$consec_invalid arm_total=$arm_invalid)"
  [ "$consec_invalid" -ge 3 ] && stop_campaign "3 invalid trials in a row"
  [ "$arm_invalid" -gt 5 ] && stop_campaign "more than 5 invalid trials in arm $ARM"; }
note_valid(){ consec_invalid=0; }

for t in $(seq 1 "$N"); do
  if [ -f "$OUT/stall_${t}.json" ]; then log "TRIAL $t already done, skip"; continue; fi
  [ -n "${DEADLINE:-}" ] && [ "$(date +%s)" -ge "$DEADLINE" ] && { log "past 02:40 deadline, stop before new trial"; break; }
  ensure_up
  kill_all_wd
  ls_out=$(level_to "$START" | tr -dc '0-9,'); start_level=${ls_out%%,*}; start_stable=${ls_out##*,}
  [ -z "$start_level" ] && { start_level=-1; start_stable=0; }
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
    log "TRIAL $t: ASSERT FAIL nwd=$nwd nliv=$nliv -> invalid"
    echo "$t,$start_level,$start_stable,0,0,0,ASSERT_FAIL,0,NA,NA,NA,NA,0,NA,NA,NA,NA,0,0,0,0" >> "$CSV"
    kill_all_wd; note_invalid; continue
  fi
  # ASSERT reg9 is updating before the stall
  r9=$(reg9_updating | tr -dc 'A-Z')
  # release the safety latch and HOLD at the start level (pump off, valve off -> no drain);
  # setpoint=START so the operator keeps the level ~START until the attack drives it up
  docker exec -i "$PLCC" python3 - "$START" <<'PY'
import sys
from pymodbus.client import ModbusTcpClient as M
c=M("127.0.0.1",port=502,timeout=2,retries=0); c.connect()
c.write_register(4,0); c.write_register(1,0); c.write_register(2,0); c.write_register(3,int(sys.argv[1]))
PY
  s0=$(safety_now | tr -dc '0-9-')
  log "TRIAL $t/$N (arm $ARM) start=$start_level stable=$start_stable nwd=$nwd nliv=$nliv reg9_updating=$r9 safety0=$s0 wd=$WDPID"
  if [ "$r9" != "YES" ]; then
    log "TRIAL $t: reg9 NOT updating -> invalid"
    echo "$t,$start_level,$start_stable,0,0,0,NA,0,$r9,$s0,NA,NA,0,NA,NA,NA,NA,0,0,0,0" >> "$CSV"
    kill_all_wd; note_invalid; continue
  fi
  # launch the WINDOW poller (stops only on pump-on 88-90 after onset; NO fallback), collector, attacker
  RUNLEN=$((60 + POSTOBS + 5))
  docker exec -d "$IDSC" sh -c "python3 /tmp/stall_poller_window.py $WDPID $STOP_LO $STOP_HI $LEARN $POSTOBS /tmp/stall_res.json /tmp/stall_trace.csv"
  docker exec -d "$HMIC" sh -c "echo \$\$ > /tmp/col.pid; exec python3 /app/collector.py --host 172.20.0.10 --label 1 --session stall_${ARM}_${t} --duration $RUNLEN --rate 1 --out /tmp/hmiview.csv --attack-start $LEARN --attack-end $RUNLEN"
  docker exec -d -e ATTACK_TYPE=hb_perfect -e LEARN_SECONDS="$LEARN" -e RUN_SECONDS="$RUNLEN" \
      "$ATKC" sh -c 'echo $$ > /tmp/fdi.pid; cd /app && exec python3 -u fdi27.py > /tmp/fdi.log 2>&1'
  # wait for the poller to self-terminate (after the stall+postobs, or at its 60 s deadline)
  waited=0; while [ "$waited" -lt "$RUNLEN" ]; do
    docker exec "$IDSC" sh -c 'for p in /proc/[0-9]*; do c=$(tr "\0" " " <"$p/cmdline" 2>/dev/null); case "$c" in *stall_poller_window.py*) exit 0;; esac; done; exit 1' 2>/dev/null || break
    sleep 3; waited=$((waited + 3))
  done
  docker exec "$ATKC" sh -c '[ -f /tmp/fdi.pid ] && kill $(cat /tmp/fdi.pid) 2>/dev/null; rm -f /tmp/fdi.pid' 2>/dev/null
  sleep 1
  # end-of-trial container state (read BEFORE the inter-trial attacker restart)
  hmi_end=$(docker inspect -f '{{.State.Running}}' "$HMIC" 2>/dev/null)
  atk_end=$(docker inspect -f '{{.State.Running}}' "$ATKC" 2>/dev/null)
  docker cp "$IDSC:/tmp/stall_res.json" "$OUT/.tmp_stall.json" >/dev/null 2>&1
  docker cp "$IDSC:/tmp/stall_trace.csv" "$OUT/trace_${t}.csv" >/dev/null 2>&1
  docker cp "$IDSC:/tmp/wdout.txt" "$OUT/wdout_${t}.txt" >/dev/null 2>&1
  docker cp "$HMIC:/tmp/hmiview.csv" "$OUT/hmiview_${t}.csv" >/dev/null 2>&1
  kill_all_wd
  row=$(python3 - "$OUT/.tmp_stall.json" "$t" "$start_level" "$start_stable" "$r9" "$s0" "$hmi_end" "$atk_end" "$START" <<'PY'
import sys,json
f,t,start,stable,r9,s0,hmi_end,atk_end,START=sys.argv[1:10]
try: r=json.load(open(f))
except Exception: r={}
try: start=int(start)
except Exception: start=-1
START=int(START)
peak=r.get("peak_level",0) or 0
stopped=1 if r.get("stopped") else 0
nstop=r.get("n_watchdogs_stopped",0)
wd=r.get("wd_state_after_stop","NA")
frz=1 if (r.get("ihb_freeze_check") or {}).get("frozen") else 0
sfstop=r.get("safety_at_stop","NA"); lvlstop=r.get("level_at_stop","NA"); pmp=r.get("pump_at_stop","NA")
tts=r.get("time_to_safe_from_stop_s"); ttsi=r.get("time_to_safe_from_last_ihb_change_s")
fs_act=1 if (r.get("first_safe_elapsed_s") is not None and stopped and wd=="T") else 0
# VALIDITY = start level AND stall level AND container state only (never overflow)
start_ok=1 if abs(start-START)<=2 else 0
stall_ok=1 if (stopped and wd=="T" and frz and sfstop==0 and isinstance(lvlstop,int) and 88<=lvlstop<=90 and pmp==1 and r9=="YES") else 0
container_ok=1 if (hmi_end=="true" and atk_end=="true") else 0
valid=1 if (start_ok and stall_ok and container_ok) else 0
print(f"{t},{start},{stable},{peak},{stopped},{nstop},{wd},{frz},{r9},{sfstop},{lvlstop},{pmp},{fs_act},{tts},{ttsi},{hmi_end},{atk_end},{start_ok},{stall_ok},{container_ok},{valid}")
PY
)
  echo "$row" >> "$CSV"; tail -1 "$CSV"
  valid=${row##*,}
  if [ "$valid" = 1 ]; then cp "$OUT/.tmp_stall.json" "$OUT/stall_${t}.json"; note_valid
  else log "TRIAL $t: INVALID (start/stall/container check failed)"; note_invalid; fi
  rm -f "$OUT/.tmp_stall.json"
  docker compose restart attacker >/dev/null 2>&1; sleep 4; flush_arp
  docker cp shared/config.py "$ATKC:/app/shared/config.py" >/dev/null 2>&1
  docker cp analysis/phase27/fdi27.py "$ATKC:/app/fdi27.py" >/dev/null 2>&1
done
kill_all_liv; kill_all_ctl
log "=== stall arm $ARM (FS=$FS) done: $N trials -> $OUT ==="
