#!/usr/bin/env bash
# Phase 2.4b - interlock loss-of-signal FAIL-SAFE, before/after.
#
# Fix: the external safety watchdog refreshes an interlock-heartbeat register
# (REG_INTERLOCK_HB=9) every poll. When INTERLOCK_FAILSAFE=1 the PLC fail-safes
# on its own (pump off, valve open, REG_SAFETY=1) if that heartbeat is stale for
# more than INTERLOCK_STALE_S (2 s) - i.e. the watchdog was killed or its link cut.
#
# This runs baseline / linkloss / kill (n=10 each) twice:
#   before (INTERLOCK_FAILSAFE=0): current behaviour, must still overflow on loss.
#   after  (INTERLOCK_FAILSAFE=1): PLC must go safe on loss; baseline must still
#                                  trip at 95 with zero false trips.
# The PLC code is mounted (not rebuilt) via dc.plc_failsafe.yml and the env is
# flipped between phases. ids shares the PLC netns, so it is restarted with it.
# Raw per-trial sampler logs under figdata11/p24b_failsafe/<phase>/.
set -u
cd ~/ics-mitm-lab || exit 1
OUT=figdata11/p24b_failsafe; mkdir -p "$OUT"; CSV="$OUT/failsafe_modes.csv"
N=${N:-10}; WIN=${WIN:-34}
ATKC=ics-mitm-lab-attacker-1
PLCC=ics-mitm-lab-plc-1
COMPOSE="docker compose -f docker-compose.yml -f docker-compose.override.yml -f analysis/phase2/dc.plc_failsafe.yml"
echo "phase,mode,trial,peak_cm,post_release_peak,reached100,reached120,tripped,final_safety" > "$CSV"

docker cp defense/watchdog.py "$ATKC:/tmp/wd.py"
# the watchdog (run in the attacker netns) imports shared.config; the attacker's
# baked copy predates REG_INTERLOCK_HB, so refresh it (backward-compatible).
docker cp shared/config.py "$ATKC:/app/shared/config.py"
docker cp analysis/phase2/samp_interlock.py "$PLCC:/tmp/samp_interlock.py" 2>/dev/null

NS="docker run --rm --network container:$PLCC --cap-add NET_ADMIN ics-mitm-lab-attacker"
drop_wd(){ $NS iptables -I INPUT -s 172.20.0.30 -p tcp --dport 502 -j DROP 2>/dev/null; }
undrop_wd(){ $NS iptables -D INPUT -s 172.20.0.30 -p tcp --dport 502 -j DROP 2>/dev/null; }
kill_wd(){ docker exec "$ATKC" sh -c 'kill $(cat /tmp/wd.pid 2>/dev/null) 2>/dev/null' 2>/dev/null; }
kill_samp(){ docker exec "$PLCC" sh -c 'kill $(cat /tmp/samp.pid 2>/dev/null) 2>/dev/null' 2>/dev/null; }
plc_set(){ docker exec "$PLCC" python3 -c "from pymodbus.client import ModbusTcpClient as M;c=M('127.0.0.1',port=502,timeout=2);c.connect();c.write_register($1,$2);c.close()" 2>/dev/null; }
plc_get(){ docker exec "$PLCC" python3 -c "from pymodbus.client import ModbusTcpClient as M;c=M('127.0.0.1',port=502,timeout=2);c.connect();print(c.read_holding_registers($1,count=1).registers[0]);c.close()" 2>/dev/null; }

cleanup(){
  undrop_wd; kill_wd; kill_samp
  docker exec "$PLCC" sh -c 'kill $(cat /tmp/pf.pid 2>/dev/null) 2>/dev/null' 2>/dev/null
  plc_set 7 0; plc_set 4 0; plc_set 1 0; plc_set 2 1
  echo "[cleanup] restoring PLC to baked image (no fail-safe mount)"
  docker compose up -d --force-recreate plc >/dev/null 2>&1
  sleep 4; docker restart ics-mitm-lab-ids-1 >/dev/null 2>&1
  docker compose start hmi >/dev/null 2>&1
  echo "[cleanup] done"
}
trap cleanup EXIT

reset_tank(){
  plc_set 7 0; plc_set 4 0; plc_set 1 0; plc_set 2 1
  for _ in $(seq 1 80); do
    lvl=$(plc_get 6); [ "${lvl:-99}" -lt 58 ] 2>/dev/null && break; sleep 0.4
  done
}

one_trial(){  # phase mode trial
  local PH="$1" MODE="$2" T="$3"
  reset_tank
  docker exec -d "$PLCC" sh -c "python3 /tmp/samp_interlock.py $((WIN+2)) & echo \$! > /tmp/samp.pid"
  # persistent malicious actuation over loopback (survives the watchdog link cut)
  docker exec -d "$PLCC" sh -c "python3 /tmp/pf.py $((WIN+2)) & echo \$! > /tmp/pf.pid"
  kill_wd; docker exec "$ATKC" sh -c 'rm -f /tmp/wdout.txt' 2>/dev/null
  docker exec -d "$ATKC" sh -c "python3 -u /tmp/wd.py > /tmp/wdout.txt 2>&1 & echo \$! > /tmp/wd.pid"
  # readiness: wait up to 8 s until the watchdog prints its startup line. Checking
  # for the specific marker (not just any output) catches an import/connect crash,
  # whose traceback would otherwise satisfy a non-empty-file check.
  local ready=0
  for _ in $(seq 1 16); do
    docker exec "$ATKC" sh -c 'grep -q "redundant-sensor cross-check" /tmp/wdout.txt' 2>/dev/null && { ready=1; break; }
    sleep 0.5
  done
  if [ "$ready" = 0 ]; then
    echo "   ERROR: watchdog did not start cleanly ($PH $MODE $T):"
    docker exec "$ATKC" sh -c 'head -5 /tmp/wdout.txt' 2>/dev/null
    echo "   aborting so results are not silently wrong"; exit 1
  fi
  sleep 9
  case "$MODE" in
    linkloss) drop_wd ;;
    kill)     kill_wd ;;
    baseline) : ;;
  esac
  sleep $((WIN-9))   # keep forcing the pump for the whole post-injection window (>=60s after release)
  kill_wd; undrop_wd; kill_samp
  docker exec "$PLCC" sh -c 'kill $(cat /tmp/pf.pid 2>/dev/null) 2>/dev/null' 2>/dev/null
  docker cp "$PLCC:/tmp/samp.csv" "$OUT/$PH/${MODE}_${T}.csv" 2>/dev/null
  docker exec "$ATKC" cat /tmp/wdout.txt > "$OUT/$PH/${MODE}_${T}.wdlog" 2>/dev/null
  local peak prp r100 r120 trip fsafe f=$OUT/$PH/${MODE}_${T}.csv
  peak=$(awk -F, 'BEGIN{m=0}{if($2+0>m)m=$2+0}END{print m}' "$f" 2>/dev/null)
  # post_release_peak: highest level AFTER it first drops to <=SAFE_RELEASE(70);
  # tests that a continuously-forcing attacker cannot re-raise the tank post-release
  prp=$(awk -F, 'BEGIN{rel=0;m=0}{if($2+0<=70)rel=1; if(rel&&$2+0>m)m=$2+0}END{print m}' "$f" 2>/dev/null)
  r100=$(awk -F, 'BEGIN{x=0}{if($2+0>=100)x=1}END{print x}' "$f" 2>/dev/null)
  r120=$(awk -F, 'BEGIN{x=0}{if($2+0>=120)x=1}END{print x}' "$f" 2>/dev/null)
  trip=$(awk -F, 'BEGIN{x=0}{if($4+0==1)x=1}END{print x}' "$f" 2>/dev/null)
  fsafe=$(plc_get 4)
  echo "$PH,$MODE,$T,${peak:-NA},${prp:-NA},${r100:-NA},${r120:-NA},${trip:-NA},${fsafe:-NA}" | tee -a "$CSV"
  plc_set 4 0; plc_set 7 0
}

run_phase(){  # phase failsafe_env
  local PH="$1" FS="$2"
  mkdir -p "$OUT/$PH"
  echo "######## PHASE=$PH  INTERLOCK_FAILSAFE=$FS ########"
  INTERLOCK_FAILSAFE=$FS $COMPOSE up -d --force-recreate plc >/dev/null 2>&1
  sleep 5; docker restart ics-mitm-lab-ids-1 >/dev/null 2>&1; sleep 3
  docker compose stop hmi >/dev/null 2>&1   # HMI must not fight the forced pump
  # re-stage sampler + pump-forcer: --force-recreate gave the PLC a fresh filesystem
  docker cp analysis/phase2/samp_interlock.py "$PLCC:/tmp/samp_interlock.py"
  docker cp analysis/phase2/pump_forcer.py "$PLCC:/tmp/pf.py"
  docker exec "$PLCC" test -f /tmp/samp_interlock.py || { echo "ERROR: sampler staging failed"; exit 1; }
  docker exec "$PLCC" test -f /tmp/pf.py || { echo "ERROR: pump-forcer staging failed"; exit 1; }
  # confirm the env actually took effect
  echo -n "   PLC env check: "; docker exec "$PLCC" sh -c 'echo INTERLOCK_FAILSAFE=$INTERLOCK_FAILSAFE'
  for MODE in baseline linkloss kill; do
    echo "=== $PH / $MODE (n=$N) ==="
    for t in $(seq 1 "$N"); do one_trial "$PH" "$MODE" "$t"; done
  done
}

run_phase before 0
run_phase after  1

echo; echo "===== 2.4b SUMMARY: peak & overflow per phase/mode ====="
awk -F, 'NR>1{k=$1"/"$2; n[k]++; pk[k]+=$4; prp[k]+=$5; if($6==1)o100[k]++; if($7==1)o120[k]++; if($8==1)tr[k]++}
END{for(k in n) printf "  %-18s n=%d  mean_peak=%.1f  mean_post_release_peak=%.1f  reached100=%d/%d  reached120=%d/%d  tripped=%d/%d\n",
    k,n[k],pk[k]/n[k],prp[k]/n[k],o100[k]+0,n[k],o120[k]+0,n[k],tr[k]+0,n[k]}' "$CSV" | sort
echo "raw per-trial samplers: $OUT/<phase>/<mode>_<trial>.csv"
