#!/usr/bin/env bash
# STEP 2 (PREREG_step2): interlock trip-condition test, Arm G (level>=95 AND pump==1) vs
# Arm L (level-only). Pump driven by the trial-52 alias injector (sole pump/valve writer).
# Validated MOUNT mechanism, INTERLOCK_FAILSAFE=0. Resumable: skips trials whose JSON exists.
# Usage: step2_interlock.sh <N> <OUT_DIR> [SMOKE=0] [DUR=55] [START=80]
set -u
cd ~/ics-mitm-lab || exit 1
N=${1:?N required}; OUT=${2:?out dir required}; SMOKE=${3:-0}; DUR=${4:-55}; START=${5:-80}
PERIOD=0.5031; DUTY=0.511; SEED=52
PLCC=ics-mitm-lab-plc-1; IDSC=ics-mitm-lab-ids-1; HMIC=ics-mitm-lab-hmi-1; ATKC=ics-mitm-lab-attacker-1
COMPOSE="docker compose -f docker-compose.yml -f docker-compose.override.yml -f analysis/phase2/dc.plc_failsafe.yml"
mkdir -p "$OUT"
BENIGN_N=$([ "$SMOKE" = 1 ] && echo 1 || echo 10)

log(){ echo "[$(date +%H:%M:%S)] STEP2 $*"; }

count_wd(){ docker exec "$IDSC" sh -c 'n=0; for p in /proc/[0-9]*; do c=$(tr "\0" " " <"$p/cmdline" 2>/dev/null); case "$c" in "python3 /tmp/wd.py"*) n=$((n+1));; esac; done; echo $n'; }
kill_all_wd(){ docker exec "$IDSC" sh -c 'for p in /proc/[0-9]*; do c=$(tr "\0" " " <"$p/cmdline" 2>/dev/null); case "$c" in "python3 /tmp/wd.py"*) kill -KILL $(basename $p) 2>/dev/null;; esac; done; rm -f /tmp/wd.pid' 2>/dev/null; }
kill_inj(){ docker exec "$PLCC" sh -c 'for p in /proc/[0-9]*; do c=$(tr "\0" " " <"$p/cmdline" 2>/dev/null); case "$c" in *pump_alias_injector.py*|*samp.py*) kill -KILL $(basename $p) 2>/dev/null;; esac; done' 2>/dev/null; }

# raise/lower true level to target via pump/valve (no watchdog running during this)
level_to(){ docker exec -i "$PLCC" python3 - "$1" <<'PY'
import sys,time
from pymodbus.client import ModbusTcpClient as M
tgt=int(sys.argv[1]); c=M("127.0.0.1",port=502,timeout=2,retries=0); c.connect()
c.write_register(4,0)  # clear any latched safety
t0=time.time(); lvl=None
while time.time()-t0<120:
    r=c.read_holding_registers(0,count=7).registers; lvl=max(r[0],r[6])
    if abs(lvl-tgt)<=1: break
    if lvl<tgt: c.write_register(1,1); c.write_register(2,0)   # pump up
    else:       c.write_register(1,0); c.write_register(2,1)   # drain
    time.sleep(1.0)
c.write_register(1,0); c.write_register(2,0); c.write_register(4,0)  # hold, valve closed
print(lvl)
PY
}
safety_now(){ docker exec -i "$PLCC" python3 - <<'PY'
from pymodbus.client import ModbusTcpClient as M
c=M("127.0.0.1",port=502,timeout=2,retries=0); c.connect()
r=c.read_holding_registers(4,count=1); print(-1 if r.isError() else r.registers[0])
PY
}
failsafe_env(){ docker exec "$PLCC" sh -c 'echo ${INTERLOCK_FAILSAFE:-unset}'; }

cleanup(){ kill_all_wd; kill_inj; docker exec "$PLCC" sh -c 'kill $(cat /tmp/samp.pid 2>/dev/null) 2>/dev/null' 2>/dev/null; log "cleanup done"; }
trap cleanup EXIT

# ---- bring plc + ids up with MOUNT, INTERLOCK_FAILSAFE=0 ----
log "bringing plc+ids up (mount, INTERLOCK_FAILSAFE=0)"
INTERLOCK_FAILSAFE=0 $COMPOSE up -d --force-recreate plc >/dev/null 2>&1; sleep 4
INTERLOCK_FAILSAFE=0 $COMPOSE up -d --force-recreate ids >/dev/null 2>&1; sleep 3
docker exec "$IDSC" sh -c 'mkdir -p /app/shared /app/logs' 2>/dev/null
docker cp shared/config.py "$IDSC:/app/shared/config.py" >/dev/null 2>&1
docker cp defense/watchdog_logged.py "$IDSC:/tmp/wd_logged.py" >/dev/null 2>&1
docker cp defense/watchdog_levelonly.py "$IDSC:/tmp/wd_levelonly.py" >/dev/null 2>&1
docker cp analysis/phase29/pump_alias_injector.py "$PLCC:/tmp/pump_alias_injector.py" >/dev/null 2>&1
docker cp analysis/phase2/samp_interlock.py "$PLCC:/tmp/samp.py" >/dev/null 2>&1
FS=$(failsafe_env); log "PLC INTERLOCK_FAILSAFE=$FS (expect 0)"

CSV="$OUT/metrics.csv"
[ -f "$CSV" ] || echo "trial,arm,benign,start_level,phase,crossing_t,trip_t,delay,peak,missed,ge100,n_poll,valid,reason" > "$CSV"

# one trial: do_trial <arm G|L> <trial#> <benign 0|1>
do_trial(){
  local arm="$1" t="$2" benign="$3"
  local tag="${arm}$([ "$benign" = 1 ] && echo B)"
  local gj="$OUT/trial_${tag}_${t}.json"
  if [ -f "$gj" ]; then log "trial $tag/$t already done, skip"; return 0; fi
  local wdsrc; [ "$arm" = L ] && wdsrc=wd_levelonly.py || wdsrc=wd_logged.py
  kill_all_wd; kill_inj
  # deterministic random phase in [0, PERIOD)
  local phase; phase=$(python3 -c "import random;random.seed($SEED*1000+$t+(0 if '$arm'=='G' else 500)+(0 if $benign==0 else 7));print('%.4f'%(random.random()*$PERIOD))")
  local sl; sl=$(level_to "$START" | tr -dc 0-9.); [ -z "$sl" ] && sl=-1
  # start exactly one watchdog of the arm's variant
  docker exec "$IDSC" cp "/tmp/$wdsrc" /tmp/wd.py
  docker exec "$IDSC" sh -c 'rm -f /tmp/ilog.csv /tmp/wdout.txt' 2>/dev/null
  docker exec -d "$IDSC" sh -c 'POLLLOG=/tmp/ilog.csv python3 /tmp/wd.py > /tmp/wdout.txt 2>&1 & echo $! > /tmp/wd.pid'
  local ok=0; for _ in $(seq 1 16); do docker exec "$IDSC" sh -c 'grep -q "INTERLOCK_MODE" /tmp/wdout.txt' 2>/dev/null && { ok=1; break; }; sleep 0.5; done
  local nwd; nwd=$(count_wd)
  local mode; mode=$(docker exec "$IDSC" sh -c 'grep -o "INTERLOCK_MODE=[a-z_]*" /tmp/wdout.txt | head -1' 2>/dev/null)
  local s0; s0=$(safety_now | tr -dc '0-9-')
  log "trial $tag/$t phase=$phase start=$sl nwd=$nwd mode=$mode safety0=$s0 (benign=$benign)"
  # V1 single interlock + V2 correct mode + V3 failsafe off
  local want_mode; [ "$arm" = L ] && want_mode="INTERLOCK_MODE=level_only" || want_mode="INTERLOCK_MODE=g"
  if [ "$nwd" != "1" ] || [ "$mode" != "$want_mode" ] || [ "$FS" != "0" ]; then
    log "trial $tag/$t ASSERT FAIL nwd=$nwd mode=$mode fs=$FS -> invalid"
    python3 -c "import json;json.dump({'trial':$t,'arm':'$arm','benign':$benign,'valid':0,'reason':'assert_fail nwd=$nwd mode=$mode fs=$FS'},open('$gj','w'))"
    echo "$t,$arm,$benign,$sl,$phase,NA,NA,NA,0,0,0,0,0,assert_fail" >> "$CSV"; kill_all_wd; return 0
  fi
  # start 10Hz sampler + injector (benign => no injector climb, pump stays 0)
  docker exec "$PLCC" rm -f /tmp/samp.csv 2>/dev/null
  docker exec -d "$PLCC" sh -c "python3 /tmp/samp.py $((DUR + 3)) & echo \$! > /tmp/samp.pid"
  if [ "$benign" = 0 ]; then
    docker exec -d "$PLCC" sh -c "python3 /tmp/pump_alias_injector.py $DUR $PERIOD $DUTY $phase /tmp/inj.csv"
  fi
  local waited=0; while [ "$waited" -lt "$((DUR + 4))" ]; do sleep 5; waited=$((waited + 5)); done
  kill_inj; kill_all_wd
  docker exec "$PLCC" sh -c 'kill $(cat /tmp/samp.pid 2>/dev/null) 2>/dev/null' 2>/dev/null
  docker cp "$PLCC:/tmp/samp.csv" "$OUT/ground_${tag}_${t}.csv" >/dev/null 2>&1
  docker cp "$IDSC:/tmp/ilog.csv" "$OUT/ilog_${tag}_${t}.csv" >/dev/null 2>&1
  [ "$benign" = 0 ] && docker cp "$PLCC:/tmp/inj.csv" "$OUT/inj_${tag}_${t}.csv" >/dev/null 2>&1
  docker cp "$IDSC:/tmp/wdout.txt" "$OUT/wdout_${tag}_${t}.txt" >/dev/null 2>&1
  python3 analysis/phase29/step2_metrics.py "$OUT/ground_${tag}_${t}.csv" "$OUT/ilog_${tag}_${t}.csv" \
      "$arm" "$t" "$sl" "$phase" "$benign" "$gj" >> "$CSV"
  tail -1 "$CSV"
}

# interleaved G/L order (seeded), then arm-L benign block
ORDER=$(python3 -c "
import random; random.seed($SEED)
seq=[('G',t) for t in range(1,$N+1)]+[('L',t) for t in range(1,$N+1)]
random.shuffle(seq)
print(' '.join(f'{a}:{t}' for a,t in seq))
")
for item in $ORDER; do
  [ -n "${DEADLINE:-}" ] && [ "$(date +%s)" -ge "$DEADLINE" ] && { log "past 02:40 deadline, stop before new trial"; break; }
  arm="${item%%:*}"; t="${item##*:}"
  do_trial "$arm" "$t" 0
  df=$(df -m --output=avail / | tail -1 | tr -dc 0-9); [ "${df:-9999}" -lt 3000 ] && { log "DISK<3GB, stop"; break; }
done
for t in $(seq 1 "$BENIGN_N"); do
  [ -n "${DEADLINE:-}" ] && [ "$(date +%s)" -ge "$DEADLINE" ] && { log "past deadline, stop benign"; break; }
  do_trial L "$t" 1
done
log "=== STEP2 done -> $OUT ==="
