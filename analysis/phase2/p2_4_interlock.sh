#!/usr/bin/env bash
# Phase 2.4 - Interlock (safety watchdog) failure modes. The watchdog runs in a
# SEPARATE container (attacker netns) reading/writing PLC 172.20.0.10:502, so its
# link can be cut. In every trial the "attack" drives the process: pump on, tank
# filling toward the 95 cm safety limit. We inject one failure per mode and record
# the PEAK true level and whether it overflowed (>=100 nominal full, 120 hard cap).
# Modes: baseline | linkloss | kill | delay5s | sensorbias. n per mode default 10.
# procps (pkill/pgrep) is NOT in the attacker image -> we track PIDs in files and
# use the shell builtin `kill`. Raw per-trial sampler logs under figdata11/p24_interlock/.
set -u
cd ~/ics-mitm-lab || exit 1
OUT=figdata11/p24_interlock; mkdir -p "$OUT"; CSV="$OUT/interlock_modes.csv"
N=${N:-10}; WIN=${WIN:-34}
ATKC=$(docker ps --format '{{.Names}}' | grep -m1 attacker)
PLCC=$(docker ps --format '{{.Names}}' | grep -m1 -- '-plc-')
echo "mode,trial,peak_cm,reached100,reached120,tripped,final_safety" > "$CSV"

docker cp defense/watchdog.py "$ATKC:/tmp/wd.py"
docker exec "$ATKC" sh -c 'sed "s/time.sleep(0.5)/time.sleep(5.0)/" /tmp/wd.py > /tmp/wd_delay5.py'
docker cp analysis/phase2/samp_interlock.py "$PLCC:/tmp/samp_interlock.py"

NS="docker run --rm --network container:$PLCC --cap-add NET_ADMIN ics-mitm-lab-attacker"
drop_wd(){ $NS iptables -I INPUT -s 172.20.0.30 -p tcp --dport 502 -j DROP 2>/dev/null; }
undrop_wd(){ $NS iptables -D INPUT -s 172.20.0.30 -p tcp --dport 502 -j DROP 2>/dev/null; }
kill_wd(){ docker exec "$ATKC" sh -c 'kill $(cat /tmp/wd.pid 2>/dev/null) 2>/dev/null' 2>/dev/null; }
kill_samp(){ docker exec "$PLCC" sh -c 'kill $(cat /tmp/samp.pid 2>/dev/null) 2>/dev/null' 2>/dev/null; }

plc_set(){ docker exec "$PLCC" python3 -c "from pymodbus.client import ModbusTcpClient as M;c=M('127.0.0.1',port=502,timeout=2);c.connect();c.write_register($1,$2);c.close()" 2>/dev/null; }
plc_get(){ docker exec "$PLCC" python3 -c "from pymodbus.client import ModbusTcpClient as M;c=M('127.0.0.1',port=502,timeout=2);c.connect();print(c.read_holding_registers($1,count=1).registers[0]);c.close()" 2>/dev/null; }

cleanup(){ undrop_wd; kill_wd; kill_samp; plc_set 7 0; plc_set 4 0; plc_set 1 0; plc_set 2 1; docker compose start hmi >/dev/null 2>&1; echo "[cleanup] done (hmi restarted)"; }
trap cleanup EXIT

# Stop the HMI control loop: under attack the pump is driven directly, so the
# legitimate HMI bang-bang controller (pump off at setpoint) must not interfere.
docker compose stop hmi >/dev/null 2>&1; echo "[setup] hmi stopped for interlock test"

reset_tank(){
  plc_set 7 0; plc_set 4 0; plc_set 1 0; plc_set 2 1
  for _ in $(seq 1 80); do
    lvl=$(plc_get 6); [ "${lvl:-99}" -lt 58 ] 2>/dev/null && break; sleep 0.4
  done
}

one_trial(){
  local MODE="$1" T="$2"
  reset_tank
  docker exec -d "$PLCC" sh -c "python3 /tmp/samp_interlock.py $((WIN+2)) & echo \$! > /tmp/samp.pid"
  plc_set 2 0; plc_set 1 1          # attack: pump on, valve shut
  local WD=/tmp/wd.py; [ "$MODE" = delay5s ] && WD=/tmp/wd_delay5.py
  kill_wd; docker exec "$ATKC" sh -c 'rm -f /tmp/wdout.txt' 2>/dev/null
  docker exec -d "$ATKC" sh -c "python3 -u $WD > /tmp/wdout.txt 2>&1 & echo \$! > /tmp/wd.pid"
  # readiness: wait (max 8s) until the watchdog has actually started and is polling
  local ready=0
  for _ in $(seq 1 16); do
    docker exec "$ATKC" sh -c 'test -s /tmp/wdout.txt || test -f /app/logs/watchdog.log' 2>/dev/null && { ready=1; break; }
    sleep 0.5
  done
  [ "$ready" = 0 ] && echo "   WARN: watchdog not confirmed started (trial $MODE $T)"
  sleep 9
  case "$MODE" in
    linkloss)   drop_wd ;;
    kill)       kill_wd ;;
    sensorbias) plc_set 7 40 ;;
    baseline|delay5s) : ;;
  esac
  sleep $((WIN-9))
  kill_wd; undrop_wd; kill_samp
  docker cp "$PLCC:/tmp/samp.csv" "$OUT/${MODE}_${T}.csv" 2>/dev/null
  docker exec "$ATKC" cat /tmp/wdout.txt > "$OUT/${MODE}_${T}.wdlog" 2>/dev/null
  local peak r100 r120 trip fsafe
  peak=$(awk -F, 'BEGIN{m=0}{if($2+0>m)m=$2+0}END{print m}' "$OUT/${MODE}_${T}.csv" 2>/dev/null)
  r100=$(awk -F, 'BEGIN{x=0}{if($2+0>=100)x=1}END{print x}' "$OUT/${MODE}_${T}.csv" 2>/dev/null)
  r120=$(awk -F, 'BEGIN{x=0}{if($2+0>=120)x=1}END{print x}' "$OUT/${MODE}_${T}.csv" 2>/dev/null)
  trip=$(awk -F, 'BEGIN{x=0}{if($4+0==1)x=1}END{print x}' "$OUT/${MODE}_${T}.csv" 2>/dev/null)
  fsafe=$(plc_get 4)
  echo "$MODE,$T,${peak:-NA},${r100:-NA},${r120:-NA},${trip:-NA},${fsafe:-NA}" | tee -a "$CSV"
  plc_set 4 0; plc_set 7 0
}

for MODE in baseline linkloss kill delay5s sensorbias; do
  echo "=== mode: $MODE (n=$N) ==="
  for t in $(seq 1 "$N"); do one_trial "$MODE" "$t"; done
done

echo; echo "===== 2.4 SUMMARY: peak level & overflow per mode ====="
awk -F, 'NR>1{n[$1]++; pk[$1]+=$3; if($4==1)o100[$1]++; if($5==1)o120[$1]++; if($6==1)tr[$1]++}
END{for(m in n) printf "  %-11s n=%d  mean_peak=%.1f cm  reached100=%d/%d  reached120=%d/%d  tripped=%d/%d\n",
    m,n[m],pk[m]/n[m],o100[m]+0,n[m],o120[m]+0,n[m],tr[m]+0,n[m]}' "$CSV"
echo "raw per-trial samplers: $OUT/<mode>_<trial>.csv"
