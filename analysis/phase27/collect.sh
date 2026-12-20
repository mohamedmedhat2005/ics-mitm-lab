#!/usr/bin/env bash
# Phase 2.7 diverse data-collection harness. Records 1 Hz labelled telemetry from the
# HMI vantage (operator view reg0..5 + redundant reg6) into figdata12/<split>/.
# Rich benign (baseline, setpoint changes, operator actions, PLC restart, netem) and
# five hardened MITM attack profiles (fdi27.py), with randomized setpoint (start level
# proxy), duration, and attack onset. NO watchdog/interlock runs: we collect the raw
# attack telemetry for the independent detector layer. Label rules: see LABELS.md.
set -u
cd ~/ics-mitm-lab || exit 1
SPLIT=${1:-train}        # train | heldout
REPS=${2:-5}
REP_START=${3:-1}        # first rep number (for augmenting without overwriting)
OUT=figdata12/$SPLIT; mkdir -p "$OUT"
PLCC=ics-mitm-lab-plc-1; HMIC=ics-mitm-lab-hmi-1; ATKC=ics-mitm-lab-attacker-1
NSP="docker run --rm --network container:$PLCC --cap-add NET_ADMIN ics-mitm-lab-attacker"
NSH="docker run --rm --network container:$HMIC --cap-add NET_ADMIN ics-mitm-lab-attacker"
# Type lists are env-overridable (BTYPES / ATYPES) so augmentation runs can target a
# subset; pass ATYPES="" for a benign-only run. "drain" is a benign diversity condition:
# valve held open while the operator pumps -> pump ON but level not rising (benign
# phys_viol), which teaches the detector not to alarm on that pattern.
BENIGN_TYPES=${BTYPES-"baseline setpoint operator restart netem drain"}
ATTACK_TYPES=${ATYPES-"low_slow noise_match poll_sync multi_reg hb_perfect"}
LEARN=8

log(){ echo "[$(date +%H:%M:%S)] $*"; }
ram(){ { free -m | awk "/Mem:/{printf \"mem_used=%sMB avail=%sMB \",\$3,\$7} /Swap:/{printf \"swap=%sMB\",\$3}"; echo " @ $(date +%H:%M:%S)"; } >> figdata12/ram_collection.log 2>/dev/null; }
rand(){ echo $(( $1 + RANDOM % ($2 - $1 + 1) )); }
plc_write(){ docker exec "$PLCC" python3 -c "from pymodbus.client import ModbusTcpClient as M;c=M('127.0.0.1',port=502);c.connect();c.write_register($1,$2);c.close()" 2>/dev/null; }

stage(){
  docker cp collector.py "$HMIC:/app/collector.py" >/dev/null 2>&1
  docker cp analysis/phase27/hmi_ctl.py "$HMIC:/app/hmi_ctl.py" >/dev/null 2>&1
  docker cp analysis/phase27/fdi27.py "$ATKC:/app/fdi27.py" >/dev/null 2>&1
  docker exec "$ATKC" sh -c 'mkdir -p /app/shared' 2>/dev/null
  docker cp shared/config.py "$ATKC:/app/shared/config.py" >/dev/null 2>&1
}
ensure_ctl(){  # launch the resilient operator control loop if not already running
  docker exec "$HMIC" sh -c '[ -f /tmp/ctl.pid ] && kill -0 $(cat /tmp/ctl.pid) 2>/dev/null && exit 0; nohup python3 /app/hmi_ctl.py >/tmp/ctl.log 2>&1 & echo $! > /tmp/ctl.pid' 2>/dev/null
}
clear_netem(){ $NSP tc qdisc del dev eth0 root >/dev/null 2>&1 || true; }
flush_arp(){ $NSP ip neigh flush all >/dev/null 2>&1 || true; $NSH ip neigh flush all >/dev/null 2>&1 || true; }
ram_guard(){  # pause before a recording if available memory is low, to avoid OOM
  local avail tries=0
  while :; do
    avail=$(free -m | awk '/Mem:/{print $7}')
    [ "${avail:-0}" -ge 1500 ] && break
    log "RAM LOW: avail=${avail}MB < 1500MB -- PAUSING 15s (try $tries)"
    tries=$((tries + 1)); sleep 15
    [ "$tries" -ge 20 ] && { log "RAM still low after ~5min -- continuing with caution"; break; }
  done
}

reconverge(){
  docker compose restart attacker >/dev/null 2>&1; sleep 4; flush_arp; stage; ensure_ctl
}
cleanup(){
  docker exec "$ATKC" sh -c 'kill $(cat /tmp/atk.pid 2>/dev/null) 2>/dev/null' 2>/dev/null
  docker exec "$HMIC" sh -c 'kill $(cat /tmp/col.pid 2>/dev/null) 2>/dev/null; kill $(cat /tmp/pert.pid 2>/dev/null) 2>/dev/null' 2>/dev/null
  clear_netem; docker compose restart attacker >/dev/null 2>&1
  log "cleanup done"
}
trap cleanup EXIT

run_benign(){  # type rep
  local T="$1" R="$2" DUR SP f col
  DUR=$(rand 90 150); SP=$(rand 45 95)   # wider setpoint range -> varied fill/drain rates
  ensure_ctl
  f="$OUT/benign_${T}_${R}.csv"; col="/tmp/b.csv"
  plc_write 3 "$SP"; sleep 2
  log "BENIGN $T rep=$R dur=${DUR}s sp=$SP"
  case "$T" in
    setpoint) docker exec -d "$HMIC" sh -c 'echo $$ > /tmp/pert.pid; for i in $(seq 1 99); do python3 -c "from pymodbus.client import ModbusTcpClient as M;import random;c=M(\"172.20.0.10\",port=502);c.connect();c.write_register(3,random.randint(55,88));c.close()" 2>/dev/null; sleep 12; done' ;;
    operator) docker exec -d "$HMIC" sh -c 'echo $$ > /tmp/pert.pid; for i in $(seq 1 99); do python3 -c "from pymodbus.client import ModbusTcpClient as M;import random;c=M(\"172.20.0.10\",port=502);c.connect();c.write_register(2,random.randint(0,1));c.close()" 2>/dev/null; sleep 15; done' ;;
    netem)    local L=$((RANDOM % 3)) ND NJ
              case "$L" in 0) ND=25; NJ=5 ;; 1) ND=60; NJ=15 ;; 2) ND=100; NJ=25 ;; esac
              $NSP tc qdisc add dev eth0 root netem delay "${ND}ms" "${NJ}ms" loss "$(rand 0 4)%" >/dev/null 2>&1 ;;
    drain)    docker exec -d "$HMIC" sh -c 'echo $$ > /tmp/pert.pid; for i in $(seq 1 99); do python3 -c "from pymodbus.client import ModbusTcpClient as M;c=M(\"172.20.0.10\",port=502);c.connect();c.write_register(2,1);c.close()" 2>/dev/null; sleep 3; done' ;;
    restart)  ( sleep "$(rand 30 60)"; docker restart "$PLCC" >/dev/null 2>&1 ) & ;;
    baseline) : ;;
  esac
  docker exec "$HMIC" rm -f "$col" 2>/dev/null
  docker exec "$HMIC" python3 /app/collector.py --host 172.20.0.10 --label 0 \
      --session "benign_${T}_${R}" --duration "$DUR" --rate 1 --out "$col" >/dev/null 2>&1
  docker exec "$HMIC" sh -c 'kill $(cat /tmp/pert.pid 2>/dev/null) 2>/dev/null' 2>/dev/null
  clear_netem; wait 2>/dev/null
  docker cp "$HMIC:$col" "$f" >/dev/null 2>&1
  log "  -> $(wc -l < "$f" 2>/dev/null) rows"
}

run_attack(){  # type rep
  local T="$1" R="$2" DUR SP D ASTART f col DON DOFF
  DUR=$(rand 100 150); SP=$(rand 60 80); D=$(rand 15 35); ASTART=$((D + LEARN))
  f="$OUT/attack_${T}_${R}.csv"; col="/tmp/a.csv"
  ensure_ctl
  DON=$(python3 -c "import random;print(round(random.uniform(0.6,1.4),2))")
  DOFF=$(python3 -c "import random;print(round(random.uniform(1.5,3.0),2))")
  plc_write 3 "$SP"; sleep 3
  log "ATTACK $T rep=$R dur=${DUR}s onset=${ASTART}s sp=$SP"
  docker exec "$HMIC" rm -f "$col" 2>/dev/null
  docker exec -d "$HMIC" sh -c "echo \$\$ > /tmp/col.pid; exec python3 /app/collector.py --host 172.20.0.10 --label 1 --session attack_${T}_${R} --duration $DUR --rate 1 --out $col --attack-start $ASTART --attack-end $DUR"
  sleep "$D"
  docker exec -d -e ATTACK_TYPE="$T" -e LEARN_SECONDS="$LEARN" -e RUN_SECONDS="$((DUR - D + 5))" \
      -e DUTY_ON="$DON" -e DUTY_OFF="$DOFF" "$ATKC" sh -c "echo \$\$ > /tmp/atk.pid; cd /app && exec python3 -u fdi27.py > /tmp/atk.log 2>&1"
  local waited=$D
  while [ "$waited" -lt "$DUR" ]; do sleep 5; waited=$((waited + 5)); done
  sleep 3
  docker cp "$HMIC:$col" "$f" >/dev/null 2>&1
  log "  -> $(wc -l < "$f" 2>/dev/null) rows | atk: $(docker exec "$ATKC" sh -c 'grep learned /tmp/atk.log 2>/dev/null | head -1')"
  reconverge
}

log "=== Phase 2.7 collection: split=$SPLIT reps=$REPS start=$REP_START -> $OUT ==="
log "    benign=[$BENIGN_TYPES] attack=[$ATTACK_TYPES]"
stage; ensure_ctl; reconverge
for R in $(seq "$REP_START" $((REP_START + REPS - 1))); do
  for T in $BENIGN_TYPES; do ram; ram_guard; run_benign "$T" "$R"; done
  for T in $ATTACK_TYPES; do ram; ram_guard; run_attack "$T" "$R"; done
done
log "=== collection done: $(ls "$OUT"/*.csv 2>/dev/null | wc -l) recordings in $OUT ==="
