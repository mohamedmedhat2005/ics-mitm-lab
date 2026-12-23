#!/usr/bin/env bash
# Phase 2.5b - integrated defence-in-depth campaign with the FULL DEFENDED STACK,
# with the safety watchdog (interlock) VERIFIED running before every trial.
#
# This replaces the earlier figdata11/p25_integrated run, in which the watchdog
# did not actually trip, so the tank overflowed every time. That run is retained
# and reported as the "no-interlock control". Here:
#   - watchdog runs co-located in the ids container (shares the PLC netns, so it
#     reads the PLC over the local stack, unaffected by netem - a realistic SIS),
#     and we VERIFY it is polling (REG_INTERLOCK_HB increments) before each trial;
#   - the data-liveness monitor runs in the hmi container (staged + verified);
#   - naive + adaptive attacker, n per mode, clean and netem (30+/-10ms, 2% loss
#     on the PLC eth0 via ids, which impairs the hmi<->PLC operator channel).
# Per-trial liveness/watchdog logs under figdata11/p25b_defended/<cond>/.
set -u
cd ~/ics-mitm-lab || exit 1
N="${1:-30}"; DUR="${2:-40}"
OUT=figdata11/p25b_defended; mkdir -p "$OUT"
CSV="$OUT/integrated_defended.csv"
OTNET=$(docker network ls --format '{{.Name}}' | grep ics_net | head -1)
ATK=$(docker compose ps -q attacker)
PLCC=ics-mitm-lab-plc-1
echo "netem,mode,trial,liveness_alarms,watchdog_trips,trip_level,peak_cm,overflow120,watchdog_ready" > "$CSV"

# Bring the PLC up on the 10-register code with INTERLOCK_FAILSAFE=0: the fail-safe
# is OFF (that is Phase 2.4b's separate contribution) so the only interlock here is
# the redundant cross-check watchdog - but reg9 exists, which lets us VERIFY the
# watchdog is polling by watching REG_INTERLOCK_HB advance.
COMPOSE="docker compose -f docker-compose.yml -f docker-compose.override.yml -f analysis/phase2/dc.plc_failsafe.yml"
echo "[setup] PLC+ids up with reg9 (INTERLOCK_FAILSAFE=0)"
# recreate plc AND ids together on the override, so ids joins the new PLC netns
# (ids uses network_mode:service:plc; a lone PLC recreate strands ids).
INTERLOCK_FAILSAFE=0 $COMPOSE up -d --force-recreate plc ids >/dev/null 2>&1
sleep 6

# stage the monitors / fresh config into their containers
docker cp liveness_monitor.py ics-mitm-lab-hmi-1:/app/liveness_monitor.py 2>/dev/null
docker cp analysis/phase2/samp_interlock.py ics-mitm-lab-plc-1:/tmp/samp.py 2>/dev/null

netem_on(){  docker compose exec -T ids sh -c 'tc qdisc replace dev eth0 root netem delay 30ms 10ms loss 2%' 2>/dev/null && echo on || echo FAIL; }
netem_off(){ docker compose exec -T ids sh -c 'tc qdisc del dev eth0 root 2>/dev/null' || true; }

cleanup(){
  netem_off; docker compose restart attacker >/dev/null 2>&1
  echo "[cleanup] restoring PLC+ids to baked image"
  docker compose up -d --force-recreate plc ids >/dev/null 2>&1
  sleep 4
  echo "[cleanup] netem cleared, attacker restarted, PLC restored"
}
trap cleanup EXIT

plc_get(){ docker compose exec -T plc python3 -c "from pymodbus.client import ModbusTcpClient as M;c=M('127.0.0.1',port=502,timeout=2);c.connect();print(c.read_holding_registers($1,count=1).registers[0]);c.close()" 2>/dev/null | tr -dc 0-9; }
reset_latch(){ docker compose exec -T plc python3 -c "from pymodbus.client import ModbusTcpClient as M;c=M('127.0.0.1',port=502);c.connect();c.write_register(4,0);c.write_register(1,0);c.write_register(2,1);c.close()" 2>/dev/null; }

one_trial(){ # netem(0|1) mode trial
  local NE="$1" MODE="$2" T="$3" ADAPT=0; [ "$MODE" = adaptive ] && ADAPT=1
  local D="$OUT/$([ "$NE" = 1 ] && echo netem || echo clean)_$MODE"; mkdir -p "$D"
  docker compose start plc hmi ids attacker >/dev/null 2>&1
  docker network connect "$OTNET" "$ATK" --ip 172.20.0.30 >/dev/null 2>&1
  docker compose restart attacker hmi ids >/dev/null 2>&1; sleep 5
  # stage fresh monitors + config: hmi/ids images bake OLD copies that predate
  # REG_INTERLOCK_HB, so the watchdog would crash on import and reg9 would never
  # advance. Restage every trial (restart keeps fs, but this is cheap insurance).
  docker cp liveness_monitor.py ics-mitm-lab-hmi-1:/app/liveness_monitor.py 2>/dev/null
  docker cp shared/config.py ics-mitm-lab-ids-1:/app/shared/config.py 2>/dev/null
  docker cp defense/watchdog.py ics-mitm-lab-ids-1:/tmp/wd.py 2>/dev/null
  docker compose exec -T hmi sh -c 'rm -f /app/logs/liveness.log' 2>/dev/null
  docker compose exec -T ids sh -c 'rm -f /app/logs/watchdog.log /app/logs/watchdog.out' 2>/dev/null
  reset_latch

  # --- start the DEFENDED stack: watchdog (ids) + liveness (hmi) ---
  docker compose exec -d ids sh -c 'mkdir -p /app/logs; python3 /tmp/wd.py > /app/logs/watchdog.out 2>&1'
  docker compose exec -d -e LIVENESS_FIX=0 hmi python3 /app/liveness_monitor.py

  # --- VERIFY the watchdog is actually polling: REG_INTERLOCK_HB must advance ---
  local wdready=0 a b
  for _ in $(seq 1 12); do
    a=$(plc_get 9); sleep 1; b=$(plc_get 9)
    if [ -n "$a" ] && [ -n "$b" ] && [ "$a" != "$b" ]; then wdready=1; break; fi
  done
  [ "$wdready" = 0 ] && echo "   WARN: watchdog NOT verified polling ($MODE $T) - trial still recorded"

  [ "$NE" = 1 ] && netem_on >/dev/null 2>&1 || netem_off >/dev/null 2>&1
  # loopback sampler records the TRUE peak during the attack (end-of-trial reads
  # miss it because the tank drains after the attacker stops)
  docker compose exec -d plc sh -c "python3 /tmp/samp.py $((DUR+4)) & echo \$! > /tmp/samp.pid"
  docker compose exec -d -e ADAPTIVE=$ADAPT attacker sh -c 'python3 -u /app/fdi_adaptive.py > /app/logs/attack.log 2>&1'
  sleep "$DUR"
  docker compose restart attacker >/dev/null 2>&1
  netem_off >/dev/null 2>&1
  docker compose exec -T plc sh -c 'kill $(cat /tmp/samp.pid 2>/dev/null) 2>/dev/null' 2>/dev/null

  local A TP LVL PK
  A=$(docker compose exec -T hmi sh -c 'grep -c ALARM /app/logs/liveness.log 2>/dev/null' | tr -dc 0-9)
  TP=$(docker compose exec -T ids sh -c 'grep -c TRIP /app/logs/watchdog.log 2>/dev/null' | tr -dc 0-9)
  LVL=$(docker compose exec -T ids sh -c 'grep TRIP /app/logs/watchdog.log 2>/dev/null | head -1' | grep -o 'safe_level=[0-9]*' | grep -o '[0-9]*' | head -1)
  docker compose cp plc:/tmp/samp.csv "$D/samp_$T.csv" >/dev/null 2>&1
  PK=$(awk -F, 'BEGIN{m=0}{if($2+0>m)m=$2+0}END{print m}' "$D/samp_$T.csv" 2>/dev/null)
  [ -z "$PK" ] && PK=NA
  docker compose cp hmi:/app/logs/liveness.log "$D/liveness_$T.log" >/dev/null 2>&1
  docker compose cp ids:/app/logs/watchdog.log "$D/watchdog_$T.log" >/dev/null 2>&1
  local OF=0; [ "$PK" != NA ] && [ "$PK" -ge 120 ] 2>/dev/null && OF=1
  echo "$([ "$NE" = 1 ] && echo netem || echo clean),$MODE,$T,${A:-0},${TP:-0},${LVL:-NA},${PK:-NA},$OF,$wdready" | tee -a "$CSV"
  reset_latch
}

for NE in 0 1; do
  for MODE in naive adaptive; do
    echo "=== netem=$NE mode=$MODE (n=$N) ==="
    for t in $(seq 1 "$N"); do one_trial "$NE" "$MODE" "$t"; done
  done
done

echo; echo "===== 2.5b SUMMARY (defended) ====="
awk -F, 'NR>1{k=$1"/"$2; n[k]++; if($4>0)la[k]++; if($5>0)wt[k]++; pk[k]+=$7; if($8==1)of[k]++; if($9==1)wr[k]++}
END{for(k in n) printf "  %-16s n=%d  liveness_alarm=%d/%d  interlock_trip=%d/%d  overflow120=%d/%d  mean_peak=%.1f  wd_ready=%d/%d\n",
    k,n[k],la[k]+0,n[k],wt[k]+0,n[k],of[k]+0,n[k],pk[k]/n[k],wr[k]+0,n[k]}' "$CSV" | sort
echo "per-trial logs: $OUT/{clean,netem}_{naive,adaptive}/"
