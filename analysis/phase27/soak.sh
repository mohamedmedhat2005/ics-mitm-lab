#!/usr/bin/env bash
# Phase 2.7 step 5: SCALED SOAK (benign, unattended). Continuous benign operation for SOAK_SECS,
# with a changing-conditions segment (setpoint sweep + drain), a communication-impairment segment
# (netem on the PLC link), and one restart-recovery event. No attacker (safe to run unattended).
# Monitors every 60 s: available RAM, per-container CPU/MEM, cumulative liveness ALARM and watchdog
# SAFETY-TRIP counts (=> false-alarms/hour). Rotates telemetry per CHUNK for offline detector FP.
# Output figdata13/soak/. Keep ALL negatives.
set -u
cd ~/ics-mitm-lab || exit 1
SOAK_SECS=${1:-18000}        # ~5 h default
CHUNK=${2:-600}             # 10 min telemetry chunks
IMP_START=${3:-9000}       # impairment window start (s into soak)
IMP_DUR=${4:-1200}         # impairment window length (20 min)
RESTART_AT=${5:-6000}      # restart-recovery event time (s into soak)
PLCC=ics-mitm-lab-plc-1; HMIC=ics-mitm-lab-hmi-1; IDSC=ics-mitm-lab-ids-1; ATKC=ics-mitm-lab-attacker-1
OUT=figdata13/soak; mkdir -p "$OUT"
MON="$OUT/soak_monitor.csv"; EV="$OUT/soak_events.log"
log(){ echo "[$(date +%H:%M:%S)] $*" | tee -a "$EV"; }
rand(){ echo $(( $1 + RANDOM % ($2 - $1 + 1) )); }
set_sp(){ docker exec "$PLCC" python3 -c "from pymodbus.client import ModbusTcpClient as M;c=M('127.0.0.1',port=502);c.connect();c.write_register(4,0);c.write_register(3,$1);c.close()" 2>/dev/null; }
ensure_ctl(){ docker exec "$HMIC" sh -c '[ -f /tmp/ctl.pid ] && kill -0 $(cat /tmp/ctl.pid) 2>/dev/null && exit 0; nohup python3 /app/hmi_ctl.py >/tmp/ctl.log 2>&1 & echo $! > /tmp/ctl.pid' 2>/dev/null; }
clear_netem(){ docker exec "$IDSC" tc qdisc del dev eth0 root 2>/dev/null || true; }

cleanup(){
  docker exec "$PLCC" sh -c 'kill $(cat /tmp/samp.pid 2>/dev/null) 2>/dev/null' 2>/dev/null
  docker exec "$HMIC" sh -c 'kill $(cat /tmp/col.pid 2>/dev/null) 2>/dev/null' 2>/dev/null
  clear_netem
  log "soak cleanup done"
}
trap cleanup EXIT

# stage + start defenses (no attacker)
docker cp collector.py "$HMIC:/app/collector.py" >/dev/null 2>&1
docker cp analysis/phase27/hmi_ctl.py "$HMIC:/app/hmi_ctl.py" >/dev/null 2>&1
docker cp liveness_monitor.py "$HMIC:/app/liveness_monitor.py" >/dev/null 2>&1
docker cp shared/config.py "$IDSC:/app/shared/config.py" >/dev/null 2>&1
docker cp defense/watchdog.py "$IDSC:/tmp/wd.py" >/dev/null 2>&1
docker cp analysis/phase2/samp_interlock.py "$PLCC:/tmp/samp.py" >/dev/null 2>&1
docker exec "$IDSC" sh -c 'rm -f /tmp/wdout.txt /app/logs/watchdog.log; mkdir -p /app/logs' 2>/dev/null
docker exec -d "$IDSC" sh -c 'python3 /tmp/wd.py > /tmp/wdout.txt 2>&1 & echo $! > /tmp/wd.pid'
docker exec "$HMIC" sh -c 'rm -f /app/logs/liveness.log; mkdir -p /app/logs' 2>/dev/null
docker exec -d -e LIVENESS_FIX=1 "$HMIC" python3 /app/liveness_monitor.py
set_sp 70; ensure_ctl
log "soak start: SOAK_SECS=$SOAK_SECS CHUNK=$CHUNK IMP=[$IMP_START,+$IMP_DUR] RESTART_AT=$RESTART_AT"

echo "epoch,elapsed_s,avail_mb,plc_cpu,plc_mem,hmi_cpu,hmi_mem,ids_cpu,ids_mem,liveness_alarms,watchdog_trips,phase" > "$MON"

t0=$(date +%s); chunk=0; started_chunk=-1; imp_on=0; restart_done=0
while :; do
  now=$(date +%s); el=$((now - t0))
  [ "$el" -ge "$SOAK_SECS" ] && break

  # rotate telemetry chunk every CHUNK seconds (changing conditions: new setpoint; occasional drain)
  cur_chunk=$((el / CHUNK))
  if [ "$cur_chunk" != "$started_chunk" ]; then
    docker exec "$PLCC" sh -c 'kill $(cat /tmp/samp.pid 2>/dev/null) 2>/dev/null' 2>/dev/null
    docker exec "$HMIC" sh -c 'kill $(cat /tmp/col.pid 2>/dev/null) 2>/dev/null' 2>/dev/null
    [ "$started_chunk" -ge 0 ] && {
      docker cp "$PLCC:/tmp/samp.csv" "$OUT/ground_soak_${started_chunk}.csv" >/dev/null 2>&1
      docker cp "$HMIC:/tmp/soak.csv" "$OUT/hmiview_soak_${started_chunk}.csv" >/dev/null 2>&1
    }
    SP=$(rand 55 85); set_sp "$SP"; ensure_ctl
    # drain pulse on odd chunks (valve open benign disturbance)
    [ $((cur_chunk % 2)) -eq 1 ] && docker exec -d "$HMIC" sh -c 'python3 -c "from pymodbus.client import ModbusTcpClient as M;import time;c=M(\"172.20.0.10\",port=502);c.connect();[ (c.write_register(2,1),time.sleep(3)) for _ in range(20)];c.close()"' 2>/dev/null
    docker exec "$PLCC" rm -f /tmp/samp.csv 2>/dev/null; docker exec "$HMIC" rm -f /tmp/soak.csv 2>/dev/null
    docker exec -d "$PLCC" sh -c "python3 /tmp/samp.py $((CHUNK + 5)) & echo \$! > /tmp/samp.pid"
    docker exec -d "$HMIC" sh -c "echo \$\$ > /tmp/col.pid; exec python3 /app/collector.py --host 172.20.0.10 --label 0 --session soak_${cur_chunk} --duration $CHUNK --rate 1 --out /tmp/soak.csv"
    started_chunk=$cur_chunk
    log "chunk $cur_chunk sp=$SP el=${el}s"
  fi

  # impairment window
  phase="benign"
  if [ "$el" -ge "$IMP_START" ] && [ "$el" -lt "$((IMP_START + IMP_DUR))" ]; then
    phase="impair"; [ "$imp_on" = 0 ] && { docker exec "$IDSC" tc qdisc add dev eth0 root netem delay 30ms 10ms loss 2% 2>/dev/null && log "IMPAIRMENT ON (netem) el=${el}s"; imp_on=1; }
  else
    [ "$imp_on" = 1 ] && { clear_netem; log "IMPAIRMENT OFF el=${el}s"; imp_on=0; }
  fi

  # restart-recovery event (once): restart liveness monitor, measure recovery to first poll
  if [ "$restart_done" = 0 ] && [ "$el" -ge "$RESTART_AT" ]; then
    log "RESTART-RECOVERY: restarting liveness monitor el=${el}s"
    docker exec "$HMIC" sh -c 'pkill -f liveness_monitor.py 2>/dev/null; rm -f /app/logs/liveness.log' 2>/dev/null
    rt0=$(date +%s.%N)
    docker exec -d -e LIVENESS_FIX=1 "$HMIC" python3 /app/liveness_monitor.py
    for _ in $(seq 1 60); do docker exec "$HMIC" sh -c 'grep -q poll /app/logs/liveness.log' 2>/dev/null && break; sleep 0.5; done
    rt1=$(date +%s.%N); rec=$(awk "BEGIN{print $rt1-$rt0}")
    log "RESTART-RECOVERY: liveness resumed after ${rec}s"
    echo "liveness_restart_recovery_s,$rec" >> "$OUT/soak_recovery.csv"
    restart_done=1
  fi

  # per-minute monitor sample
  stats=$(docker stats --no-stream --format '{{.Name}} {{.CPUPerc}} {{.MemUsage}}' 2>/dev/null)
  gv(){ echo "$stats" | awk -v n="$1" '$1==n{gsub("%","",$2); print $2" "$3}'; }
  read pcpu pmem <<<"$(gv $PLCC)"; read hcpu hmem <<<"$(gv $HMIC)"; read icpu imem <<<"$(gv $IDSC)"
  avail=$(free -m | awk '/^Mem:/{print $7}')
  la=$(docker exec "$HMIC" sh -c 'grep -c ALARM /app/logs/liveness.log 2>/dev/null' | tr -dc 0-9)
  wt=$(docker exec "$IDSC" sh -c 'grep -c "SAFETY TRIP" /app/logs/watchdog.log 2>/dev/null' | tr -dc 0-9)
  echo "$(date +%s),$el,${avail:-NA},${pcpu:-NA},${pmem:-NA},${hcpu:-NA},${hmem:-NA},${icpu:-NA},${imem:-NA},${la:-0},${wt:-0},$phase" >> "$MON"
  # RAM guard
  if [ "${avail:-9999}" -lt 1500 ]; then log "RAM low ($avail MB) - pausing drain/producers 30s"; sleep 30; fi
  sleep 60
done

# final chunk flush
docker exec "$PLCC" sh -c 'kill $(cat /tmp/samp.pid 2>/dev/null) 2>/dev/null' 2>/dev/null
docker exec "$HMIC" sh -c 'kill $(cat /tmp/col.pid 2>/dev/null) 2>/dev/null' 2>/dev/null
docker cp "$PLCC:/tmp/samp.csv" "$OUT/ground_soak_${started_chunk}.csv" >/dev/null 2>&1
docker cp "$HMIC:/tmp/soak.csv" "$OUT/hmiview_soak_${started_chunk}.csv" >/dev/null 2>&1
clear_netem
log "=== soak done: elapsed ${el}s, chunks $((started_chunk+1)) -> $OUT ==="
