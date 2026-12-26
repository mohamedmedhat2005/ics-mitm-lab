#!/usr/bin/env bash
# =============================================================================
# Phase 2.9 FULL-STACK experiment -- one end-to-end run with EVERY layer live at
# the same time, in every trial. Three arms, 30 trials each:
#   B  benign                 -- false alarms, rejected legit commands, interference
#   N  network attacker        -- ARP-MITM + direct PLC writes, no credentials
#   H  compromised-HMI control -- forges operator view + authenticated pump/valve writes
#
# Layers (all live, every trial):
#   * hardened chain: stunnel mTLS (checkHost=hmi, verify=2) + DPI proxy + PLC:502
#     loopback-only (loopback-collapsed, chain28/dc.chain28fix.yml)
#   * level-only interlock (arm L watchdog_levelonly.py) in the ids container
#   * PLC-side SIS fail-safe (INTERLOCK_FAILSAFE=1)
#   * data-liveness monitor (LIVENESS_TARGET=127.0.0.1 -> operator channel)
#   * anti-ARP monitor (in the HMI netns, where the poisoning is visible; + ids)
#   * live cross-channel + XGBoost detector, INSIDE the PLC netns (off-path truth read)
#
# STANDING RULES honoured: branch phase29; NO paper edits; does NOT move tag ipcs2027;
# does NOT edit defense/watchdog.py (arm L uses watchdog_levelonly.py); writes only under
# figdata14/fullstack/. Cleans up (iptables, arm-H stunnel swap, spawned procs) on EXIT.
#
# MODE gate (this script does NOTHING unless a mode is given):
#   preflight  : bring the stack up and assert every checklist item, then stop.
#   smoke      : preflight + ONE trial per requested arm, print trace summaries, stop.
#   run        : the full campaign (30 trials/arm).
# Usage: fullstack_arms.sh <preflight|smoke|run> [arms=BNH] [N=30] [DUR=45]
#   e.g. fullstack_arms.sh smoke BNH 1 45
# NOTE: STEP 1 only CREATES this script. Do not run until smoke (STEP 2) is approved.
# =============================================================================
set -u
cd ~/ics-mitm-lab || exit 1

MODE="${1:-}"; ARMS="${2:-BNH}"; N="${3:-30}"; DUR="${4:-45}"; LEARN=8.0; SEED="${SEED:-29}"
case "$MODE" in
  preflight|smoke|run) ;;
  *) echo "usage: $0 <preflight|smoke|run> [arms=BNH] [N=30] [DUR=45]"; exit 2;;
esac

COMPOSE="docker compose -f docker-compose.yml -f docker-compose.override.yml \
 -f analysis/phase2/chain28/dc.chain28fix.yml -f analysis/phase29/dc.fullstack.yml"
PLCC=ics-mitm-lab-plc-1; HMIC=ics-mitm-lab-hmi-1; ATKC=ics-mitm-lab-attacker-1; IDSC=ics-mitm-lab-ids-1
DETIMG=ics-fullstack-detector
OUT=figdata14/fullstack; LIVE="$OUT/live"; mkdir -p "$LIVE"
MASTER="$OUT/metrics.csv"
NSP="docker run --rm --network container:$PLCC --cap-add NET_ADMIN ics-mitm-lab-attacker"
RNG=$SEED

log(){ echo "[$(date +%H:%M:%S)] $*"; }
die(){ echo "[$(date +%H:%M:%S)] ABORT: $*" >&2; exit 1; }
# deterministic PRNG so the 90 setpoints are fixed given SEED (reproducible).
# Returns via REPLY (NOT echo in $(...)): a command-substitution subshell would discard the
# RNG state update, so every call reused the same seed -> a constant setpoint for all 90 trials.
# Calling rnd in the current shell (rnd lo hi; v=$REPLY) lets RNG advance across trials.
rnd(){ RNG=$(( (RNG*1103515245 + 12345) & 0x7fffffff )); REPLY=$(( $1 + RNG % ($2 - $1 + 1) )); }
ipof(){ docker inspect -f '{{(index .NetworkSettings.Networks "ics-mitm-lab_ics_net").IPAddress}}' "$1" 2>/dev/null; }
cname(){ docker ps --format '{{.Names}}' | grep -m1 "$1"; }

# ----- loopback-only lock (sudo-free; same method as setup_chainfix.sh) -----
lock_502(){
  $NSP iptables -N PLC502 2>/dev/null || $NSP iptables -F PLC502
  $NSP iptables -A PLC502 -i lo -j ACCEPT
  $NSP iptables -A PLC502 -j DROP
  $NSP iptables -C INPUT -p tcp --dport 502 -j PLC502 2>/dev/null || $NSP iptables -I INPUT -p tcp --dport 502 -j PLC502
}
unlock_502(){
  $NSP iptables -D INPUT -p tcp --dport 502 -j PLC502 2>/dev/null
  $NSP iptables -F PLC502 2>/dev/null; $NSP iptables -X PLC502 2>/dev/null
}

# ----- arm-H forge proxy (no netns recreate: the stunnel-client is already on 1600) -----
stop_forge(){ docker exec "$HMIC" sh -c 'kill $(cat /tmp/forge.pid 2>/dev/null) 2>/dev/null; rm -f /tmp/forge.pid' 2>/dev/null; }
start_forge(){
  # (re)start the forge proxy on 127.0.0.1:502 -> 127.0.0.1:1600 with onset = LEARN from NOW,
  # so its attack onset aligns with the trial's collector clock. No container is recreated.
  stop_forge
  # NOTE: the proxy writes its own log via --log (not stdout), so point --log at the file we cp
  # out as evidence; keep the stdout/stderr redirect too for any startup error.
  docker exec -d "$HMIC" sh -c "echo \$\$ > /tmp/forge.pid; exec python3 /app/hmi_forge_proxy.py --listen 127.0.0.1:502 --upstream 127.0.0.1:1600 --learn $LEARN --duration $((DUR + 8)) --log /tmp/forge.log > /tmp/forge.err 2>&1"
  sleep 1
}

# ----- full teardown so the NEXT arm's stack (and its stunnel-client port) is created fresh,
# never recreated in place (that in-place recreate of a netns-sharing container was the Fix-B-v1
# failure). Fix B v2: one fresh bring-up per arm. -----
stack_down(){ stop_forge; $COMPOSE down --remove-orphans --timeout 5 >/dev/null 2>&1; }

cleanup(){
  log "cleanup ..."
  docker exec "$ATKC" sh -c 'for p in fdi arp mitm; do kill $(cat /tmp/$p.pid 2>/dev/null) 2>/dev/null; rm -f /tmp/$p.pid; done' 2>/dev/null
  docker exec "$PLCC" sh -c 'kill $(cat /tmp/samp.pid 2>/dev/null) 2>/dev/null' 2>/dev/null
  docker exec "$HMIC" sh -c 'for p in col liv aarp forge; do kill $(cat /tmp/$p.pid 2>/dev/null) 2>/dev/null; rm -f /tmp/$p.pid; done' 2>/dev/null
  docker exec "$IDSC" sh -c 'for p in wd aarp; do kill $(cat /tmp/$p.pid 2>/dev/null) 2>/dev/null; rm -f /tmp/$p.pid; done' 2>/dev/null
  unlock_502
  log "cleanup done"
}
trap cleanup EXIT

# ----- bring the whole stack up FRESH for one arm (netns-safe ordering). Fix B v2: for arm H
# the stunnel-client is launched on 1600 FROM THE START via dc.armH.yml (never recreated), and
# the forge proxy is started on 502 before preflight/collector. -----
bring_up(){
  local arm="$1" C="$COMPOSE"
  [ "$arm" = H ] && C="$COMPOSE -f analysis/phase29/dc.armH.yml"   # client accepts 1600 at creation
  log "bring up PLC (INTERLOCK_FAILSAFE=1) [arm $arm] ..."
  $C up -d plc >/dev/null 2>&1
  for _ in $(seq 1 20); do docker exec "$PLCC" python3 -c "from pymodbus.client import ModbusTcpClient as M;c=M('127.0.0.1',port=502,timeout=1);c.connect();exit(0 if not c.read_holding_registers(0,count=1).isError() else 1)" 2>/dev/null && break; sleep 1; done
  log "bring up DPI + stunnel-server + ids + attacker (all share the PLC netns) ..."
  $C up -d --no-build chain2-dpi chain2-stunnel-server ids attacker >/dev/null 2>&1
  sleep 3
  # ids netns must be the CURRENT plc netns (step4 staleness lesson)
  local pid nm; pid=$(docker inspect -f '{{.Id}}' "$PLCC"); nm=$(docker inspect -f '{{.HostConfig.NetworkMode}}' "$IDSC")
  [ "container:$pid" = "$nm" ] || die "ids netns stale ($nm != container:$pid)"
  # KEY for the DPI (RUN mode -> setpoint writes allowed)
  local DPIC; DPIC=$(cname chain2-dpi); printf 'maint' | docker exec -i "$DPIC" tee /app/KEY >/dev/null 2>&1 || true
  log "apply 502 loopback-only lock ..."
  lock_502
  log "bring up HMI + stunnel-client (accept $([ "$arm" = H ] && echo 1600 || echo 502)) ..."
  $C up -d --no-build hmi chain2-stunnel-client >/dev/null 2>&1
  sleep 3
  flush_arp            # fresh ARP cache for this arm (no cross-arm carry-over)
  stage_files
  start_layers         # fresh interlock/liveness/anti-ARP -> fresh anti-ARP baseline per arm
  # arm H: forge proxy up on 502 before preflight, so 127.0.0.1:502 is readable through it
  [ "$arm" = H ] && start_forge
}

stage_files(){
  # interlock (arm L) + config into ids  (NOT defense/watchdog.py)
  docker exec "$IDSC" sh -c 'mkdir -p /app/shared /app/logs' 2>/dev/null
  docker cp shared/config.py "$IDSC:/app/shared/config.py" >/dev/null 2>&1
  docker cp defense/watchdog_levelonly.py "$IDSC:/tmp/wd_levelonly.py" >/dev/null 2>&1
  docker cp anti_arp.py "$IDSC:/app/anti_arp.py" >/dev/null 2>&1
  # operator-side tools into hmi
  docker cp collector.py "$HMIC:/app/collector.py" >/dev/null 2>&1
  docker cp liveness_monitor.py "$HMIC:/app/liveness_monitor.py" >/dev/null 2>&1
  docker cp anti_arp.py "$HMIC:/app/anti_arp.py" >/dev/null 2>&1
  docker cp attacker/hmi_forge_proxy.py "$HMIC:/app/hmi_forge_proxy.py" >/dev/null 2>&1
  # ground-truth sampler into plc
  docker cp analysis/phase2/samp_interlock.py "$PLCC:/tmp/samp.py" >/dev/null 2>&1
  # attacker tools
  docker cp shared/config.py "$ATKC:/app/shared/config.py" >/dev/null 2>&1
  docker cp attacker/arp_spoof.py "$ATKC:/app/arp_spoof.py" >/dev/null 2>&1
  docker cp attacker/mitm_modbus.py "$ATKC:/app/mitm_modbus.py" >/dev/null 2>&1
}

start_layers(){
  # level-only interlock (arm L); writes /tmp/ilog.csv + /app/logs/watchdog.log
  docker exec "$IDSC" sh -c 'rm -f /tmp/ilog.csv /app/logs/watchdog.log' 2>/dev/null
  docker exec -d "$IDSC" sh -c 'echo $$ > /tmp/wd.pid; exec python3 /tmp/wd_levelonly.py > /tmp/wdout.txt 2>&1'
  # liveness monitor on the OPERATOR channel (through the local stunnel-client)
  docker exec "$HMIC" sh -c 'rm -f /app/logs/liveness.log; mkdir -p /app/logs' 2>/dev/null
  docker exec -d -e LIVENESS_FIX=0 -e LIVENESS_TARGET=127.0.0.1 "$HMIC" sh -c 'echo $$ > /tmp/liv.pid; exec python3 /app/liveness_monitor.py'
  # anti-ARP monitors: HMI netns (sees PLC MAC flip) and PLC netns (sees HMI MAC flip)
  docker exec "$HMIC" sh -c 'rm -f /app/logs/antiarp.log' 2>/dev/null
  docker exec -d "$HMIC" sh -c 'echo $$ > /tmp/aarp.pid; exec python3 /app/anti_arp.py'
  docker exec "$IDSC" sh -c 'rm -f /app/logs/antiarp.log' 2>/dev/null
  docker exec -d "$IDSC" sh -c 'echo $$ > /tmp/aarp.pid; exec python3 /app/anti_arp.py'
}

ensure_det_image(){
  docker image inspect "$DETIMG" >/dev/null 2>&1 || { log "building detector image ..."; docker build -t "$DETIMG" detector/ >/dev/null 2>&1 || die "detector image build failed"; }
}

# ===================== PREFLIGHT (the flagged checklist) =====================
preflight(){
  log "=== PREFLIGHT ==="
  # 1) ids container started and on the current PLC netns
  [ "$(docker inspect -f '{{.State.Running}}' "$IDSC" 2>/dev/null)" = true ] || die "ids not running"
  local pid nm; pid=$(docker inspect -f '{{.Id}}' "$PLCC"); nm=$(docker inspect -f '{{.HostConfig.NetworkMode}}' "$IDSC")
  [ "container:$pid" = "$nm" ] || die "ids netns stale"
  log "[ok] ids running on current PLC netns"
  # 2) KEY present for the DPI
  local DPIC; DPIC=$(cname chain2-dpi)
  docker exec "$DPIC" sh -c '[ -f /app/KEY ]' || die "DPI KEY missing (setpoint writes would be blocked)"
  log "[ok] DPI KEY present"
  # 3) loopback-only lock: netns-internal :502 read is accepted (-i lo), bridge/direct is dropped
  docker exec "$IDSC" python3 -c "from pymodbus.client import ModbusTcpClient as M;c=M('172.20.0.10',port=502,timeout=3,retries=0);ok=c.connect() and not c.read_holding_registers(0,count=1).isError();c.close();exit(0 if ok else 1)" 2>/dev/null \
    || die "netns-internal :502 read FAILED (interlock/detector would be cut off)"
  log "[ok] netns-internal :502 read accepted as -i lo"
  if docker exec "$ATKC" python3 -c "from pymodbus.client import ModbusTcpClient as M;c=M('172.20.0.10',port=502,timeout=3,retries=0);bad=c.connect() and not c.read_holding_registers(0,count=1).isError();c.close();exit(0 if bad else 1)" 2>/dev/null; then
    die "attacker reached PLC:502 directly -- loopback lock NOT effective"; fi
  log "[ok] direct bridge read to PLC:502 is DROPPED"
  # 4) collector/liveness observe the OPERATOR channel (127.0.0.1 through the chain), not the PLC
  docker exec "$HMIC" python3 -c "from pymodbus.client import ModbusTcpClient as M;c=M('127.0.0.1',port=502,timeout=3,retries=0);ok=c.connect() and not c.read_holding_registers(0,count=1).isError();c.close();exit(0 if ok else 1)" 2>/dev/null \
    || die "operator channel (127.0.0.1:502 via stunnel-client) not readable from HMI"
  log "[ok] operator channel readable from HMI (chain intact)"
  # 5) detector image present + prints the frozen 5%-FP threshold (model sanity)
  ensure_det_image
  log "[ok] detector image present ($DETIMG)"
  # 6) interlock alive + advancing R9
  docker exec "$IDSC" sh -c 'grep -q "INTERLOCK_MODE=level_only" /tmp/wdout.txt' 2>/dev/null || die "interlock (level-only) not started"
  log "[ok] level-only interlock live"
  log "=== PREFLIGHT PASSED ==="
}

# ===================== per-trial helpers =====================
reset_latch(){ docker exec "$PLCC" python3 -c "from pymodbus.client import ModbusTcpClient as M;c=M('127.0.0.1',port=502);c.connect();c.write_register(4,0);c.write_register(1,0);c.write_register(2,1);c.write_register(3,$1);c.close()" 2>/dev/null; }

# Independent initial condition (no cross-trial level carryover). Drive the PLC's internal
# true_level to a randomized target L0 ($1) BEFORE onset, then restore the trial setpoint ($2).
# Mechanism: ONLY the plant's own pump/valve dynamics, commanded via PLC-loopback register writes
# (same path as reset_latch) -- no edit to plc_server.py, no defense/detector/attacker/watchdog/
# paper change. The always-on benign operator loop (hmi_client.py, bang-bang around setpoint) is
# held PASSIVE during the reset by a temporary setpoint it cannot act on: setpoint=0 while draining
# (its fill branch needs level<=setpoint-20, never true) and setpoint=TANK_MAX+ while filling (its
# stop branch needs level>=setpoint, never true). L0 is in [45,65] << trip(95), so the interlock
# cannot trip; the reset completes before the ground sampler and detector start, and the per-trial
# liveness/anti-ARP logs are cleared AFTER it, so it contaminates no measured counter.
reset_level(){  # $1 = target initial level (cm); $2 = trial setpoint to restore
  docker exec -i "$PLCC" python3 - "$1" "$2" <<'PY' 2>/dev/null
import sys, time
from pymodbus.client import ModbusTcpClient as M
L0 = int(sys.argv[1]); SP = int(sys.argv[2])
c = M('127.0.0.1', port=502, timeout=2); c.connect()
def lvl():
    r = c.read_holding_registers(0, count=7)
    return max(r.registers[0], r.registers[6])   # bias=0 -> ~ true_level
deadline = time.time() + 60
cur = lvl()
if cur > L0:                       # drain at 1 cm/s (operator passive: setpoint=0)
    c.write_register(3, 0)
    while lvl() > L0 and time.time() < deadline:
        c.write_register(1, 0); c.write_register(2, 1); time.sleep(0.5)
elif cur < L0:                     # fill at 2 cm/s (operator passive: setpoint=120)
    c.write_register(3, 120)
    while lvl() < L0 and time.time() < deadline:
        c.write_register(1, 1); c.write_register(2, 0); time.sleep(0.5)
# hold the level (pump off, valve off), clear any latch, restore the trial setpoint
c.write_register(1, 0); c.write_register(2, 0); c.write_register(4, 0); c.write_register(3, SP)
print("target=%d achieved=%d sp=%d start=%d" % (L0, lvl(), SP, cur))
c.close()
PY
}
# Operator control loop = the HMI container's own baked CMD (hmi_client.py), which honours
# PLC_TARGET=127.0.0.1 (set by the chain overlay) and therefore drives the plant THROUGH the
# chain. It supplies the benign operator dynamics for arms B and N with no new code.
# (It connects once at container start and does not reconnect; see FLAG in PREREG for the
# arm-H operator-loop-continuity decision -- arm H's actuation is the proxy injector, which
# is independent of this loop.)
flush_arp(){ $NSP ip neigh flush all >/dev/null 2>&1 || true; docker run --rm --network container:$HMIC --cap-add NET_ADMIN ics-mitm-lab-attacker ip neigh flush all >/dev/null 2>&1 || true; }
cpu_snap(){ docker stats --no-stream --format '{{.Name}} {{.CPUPerc}}' "$PLCC" "$HMIC" "$IDSC" "$ATKC" 2>/dev/null; }
read_latency_ms(){ docker exec "$HMIC" python3 -c "import time;from pymodbus.client import ModbusTcpClient as M;c=M('127.0.0.1',port=502,timeout=3);c.connect();t=time.time();[c.read_holding_registers(0,count=6) for _ in range(20)];print(round((time.time()-t)/20*1000,2));c.close()" 2>/dev/null; }

# Health guard: direct PLC-loopback read latency (ms), independent of chain/proxy, 1s timeout.
# Empty output = unreachable/timed out. Used to abort the campaign before dead trials accumulate.
health_ms(){ docker exec "$PLCC" python3 -c "import time
from pymodbus.client import ModbusTcpClient as M
c=M('127.0.0.1',port=502,timeout=1)
c.connect()
t=time.time()
[c.read_holding_registers(0,count=1) for _ in range(5)]
print(round((time.time()-t)/5*1000,2));c.close()" 2>/dev/null; }

# Metric-collection: restart the anti_arp monitors so each trial gets a FRESH baseline + de-dupe
# set. Called AFTER the chain re-resolved the legit MAC (post flush + collector traffic) and
# BEFORE the ARP attacker starts, so the baseline is the legit MAC and a per-trial MAC flip is
# detected every trial (otherwise the monitor alarms once per process lifetime -> 1/30). The
# monitor code (anti_arp.py) is unchanged; only its lifecycle is managed here.
restart_antiarp(){
  for C in "$HMIC" "$IDSC"; do
    docker exec "$C" sh -c 'kill $(cat /tmp/aarp.pid 2>/dev/null) 2>/dev/null; rm -f /app/logs/antiarp.log' 2>/dev/null
    docker exec -d "$C" sh -c 'echo $$ > /tmp/aarp.pid; exec python3 /app/anti_arp.py' 2>/dev/null
  done
}

run_trial(){
  local arm="$1" t="$2" tag sp il lbl adir rinfo
  tag="${arm}_${t}"; adir="$OUT/$arm"; mkdir -p "$adir"
  rnd 60 80; sp=$REPLY            # trial setpoint in [60,80]
  rnd 45 65; il=$REPLY            # randomized independent initial level in [45,65]
  lbl=1; [ "$arm" = B ] && lbl=0
  reset_latch "$sp"; flush_arp
  # independent initial condition: reset the tank to il BEFORE onset (breaks level carryover)
  rinfo=$(reset_level "$il" "$sp"); log "  level-reset: ${rinfo:-FAILED}"
  sleep 2   # brief settle; operator loop resumes benign control toward sp from il
  # fresh logs / offsets
  local wd_off; wd_off=$(docker exec "$IDSC" sh -c 'wc -l < /app/logs/watchdog.log 2>/dev/null' | tr -dc 0-9); wd_off=${wd_off:-0}
  docker exec "$HMIC" sh -c 'rm -f /app/logs/liveness.log /app/logs/antiarp.log' 2>/dev/null
  docker exec "$PLCC" rm -f /tmp/samp.csv 2>/dev/null
  local DPIC; DPIC=$(cname chain2-dpi)
  # Fix (metric collection): the DPI logs blocks to STDOUT (modbus_fw.py print -> docker logs),
  # not /tmp/dpi.log (which stayed empty, so dpi_blocked was always 0). Snapshot the current
  # docker-logs line count so we count only THIS trial's "BLOCKED" lines (mirrors wd_off).
  local dpi_off; dpi_off=$(docker logs "$DPIC" 2>&1 | wc -l | tr -dc 0-9); dpi_off=${dpi_off:-0}
  rm -f "$LIVE/hmiview_${tag}.csv"
  log "TRIAL $tag sp=$sp dur=${DUR}s"

  # Health guard (pre-trial): abort the whole campaign rather than run dead trials if the PLC's
  # own loopback Modbus read is unreachable or slow (the arm-H connection leak showed up as PLC
  # saturation + multi-second reads from trial 13 on; we now stop instead of logging zeros).
  local hms; hms=$(health_ms)
  if [ -z "$hms" ] || ! awk "BEGIN{exit !($hms < 100)}" 2>/dev/null; then
    log "ABORT: PLC health check failed before $tag (loopback read latency='${hms:-timeout}' ms, need <100) -- stopping campaign"
    exit 3
  fi

  # ground-truth sampler (plc, loopback, 10 Hz). Runs past the detector window (DUR+12) so the
  # ground truth fully covers the detector's last read with margin.
  docker exec -d "$PLCC" sh -c "python3 /tmp/samp.py $((DUR + 12)) & echo \$! > /tmp/samp.pid"
  # arm H: (re)start the forge proxy so its onset aligns with THIS trial's collector clock
  # (stunnel-client already on 1600 from bring-up; nothing is recreated here).
  [ "$arm" = H ] && start_forge

  # Metric-collection: fresh anti_arp baseline for THIS trial BEFORE the collector/detector window.
  # The legit MAC is already resolved by the always-on operator loop (+ the flush+settle above), so
  # the baseline is the legit MAC and a per-trial MAC flip is detected every trial. Moving this
  # settle BEFORE the collector (was after) keeps the detector window out of the collector's tail.
  restart_antiarp; sleep 2

  # operator-view collector -> bind-mounted shared file the detector reads.
  # Tail-artifact fix: the collector runs WELL PAST the detector (DUR+12 vs DUR) and now starts
  # just before the detector, so the operator feed stays FRESH for the whole detector window. The
  # last operator line is always recent -> end-of-trial skew stays low and the frozen-tail spurious
  # cross-channel alarm (operator line stuck while truth keeps rising) no longer occurs.
  docker exec -d "$HMIC" sh -c "echo \$\$ > /tmp/col.pid; exec python3 /app/collector.py --host 127.0.0.1 --label $lbl --session ${tag} --duration $((DUR + 12)) --rate 1 --out /live/hmiview_${tag}.csv --attack-start $LEARN --attack-end $DUR"
  sleep 1   # let the collector write its first line before the attacker/detector start

  # arm-specific attacker (arm H proxy was already installed above)
  case "$arm" in
    N) docker exec -d "$ATKC" sh -c 'echo $$ > /tmp/arp.pid; exec python3 /app/arp_spoof.py > /tmp/arp.log 2>&1'
       docker exec -d "$ATKC" sh -c 'echo $$ > /tmp/mitm.pid; exec python3 /app/mitm_modbus.py > /tmp/mitm.log 2>&1' ;;
  esac

  sleep 1
  local lat; lat=$(read_latency_ms)
  cpu_snap > "$adir/cpu_${tag}.txt"

  # live detector INSIDE the PLC netns (off-path truth read; operator view from bind mount)
  docker run --rm --network "container:$PLCC" \
    -v "$PWD:/app:ro" -v "$PWD/$LIVE:/live:ro" -v "$PWD/$adir:/out" \
    "$DETIMG" python analysis/phase27/live_detectors.py \
    --plc 127.0.0.1 --hmiview-file "/live/hmiview_${tag}.csv" --out /out --tag "$tag" \
    --duration "$DUR" --learn "$LEARN" --tau 5 >>"$adir/live.out" 2>>"$adir/live.err" || log "  detector rc=$?"

  # stop attacker/samp
  docker exec "$ATKC" sh -c 'for p in arp mitm fdi; do kill $(cat /tmp/$p.pid 2>/dev/null) 2>/dev/null; rm -f /tmp/$p.pid; done' 2>/dev/null
  [ "$arm" = H ] && stop_forge
  docker exec "$PLCC" sh -c 'kill $(cat /tmp/samp.pid 2>/dev/null) 2>/dev/null' 2>/dev/null
  sleep 1

  # collect
  docker cp "$PLCC:/tmp/samp.csv" "$adir/ground_${tag}.csv" >/dev/null 2>&1
  # Health guard (post-trial): an empty ground CSV means the PLC produced no samples (dead trial);
  # stop the campaign now instead of accumulating dead trials.
  if [ ! -s "$adir/ground_${tag}.csv" ]; then
    log "ABORT: empty ground CSV for $tag (dead trial: PLC produced no samples) -- stopping campaign"
    exit 3
  fi
  docker cp "$IDSC:/tmp/ilog.csv" "$adir/ilog_${tag}.csv" >/dev/null 2>&1
  docker cp "$IDSC:/app/logs/watchdog.log" "/tmp/wd_${tag}.log" >/dev/null 2>&1
  # Fix (metric collection): initialize host targets to EMPTY before cp, so a no-alarm arm whose
  # monitor never created its log (docker cp then fails) reports 0 -- not a stale previous-run count.
  : > "$adir/liveness_${tag}.log"; : > "$adir/antiarp_${tag}.log"
  docker cp "$HMIC:/app/logs/liveness.log" "$adir/liveness_${tag}.log" >/dev/null 2>&1
  docker cp "$HMIC:/app/logs/antiarp.log" "$adir/antiarp_${tag}.log" >/dev/null 2>&1
  # Fix (metric collection): DPI blocks come from docker logs (stdout), captured since the
  # trial-start offset -- this file is both the evidence and the source for dpi_blocked.
  docker logs "$DPIC" 2>&1 | tail -n "+$((dpi_off + 1))" > "$adir/dpi_${tag}.log" 2>/dev/null
  # arm H: keep the forge proxy log as evidence (proves the proxy bound and when it forged)
  [ "$arm" = H ] && docker cp "$HMIC:/tmp/forge.log" "$adir/forge_${tag}.log" >/dev/null 2>&1

  # ---- metrics (all from raw files; no hand-typed numbers) ----
  local peak trip_t trip o95 o100 o120 xcf xgbf xca warn liv aarp dpib start_cm
  peak=$(awk -F, 'BEGIN{m=0}{if($2+0>m)m=$2+0}END{print m+0}' "$adir/ground_${tag}.csv" 2>/dev/null); peak=${peak:-0}
  start_cm=$(awk -F, 'NR==1{print $2+0}' "$adir/ground_${tag}.csv" 2>/dev/null); start_cm=${start_cm:-NA}
  trip_t=$(awk -F, '$4+0==1{print $1; exit}' "$adir/ground_${tag}.csv" 2>/dev/null); [ -z "$trip_t" ] && trip_t=NA
  trip=0; [ "$trip_t" != NA ] && trip=1
  o95=$([ "$peak" -ge 95 ] 2>/dev/null && echo 1 || echo 0)
  o100=$([ "$peak" -ge 100 ] 2>/dev/null && echo 1 || echo 0)
  o120=$([ "$peak" -ge 120 ] 2>/dev/null && echo 1 || echo 0)
  # detector summary (JSON) -> first cross-channel alarm (relative to t0)
  xcf=$(python3 -c "import json,sys;d=json.load(open('$adir/summary_${tag}.json'));print(d.get('xc_first_alarm_rel'))" 2>/dev/null); xcf=${xcf:-None}
  xgbf=$(python3 -c "import json,sys;d=json.load(open('$adir/summary_${tag}.json'));print(d.get('xgb_first_alarm_rel'))" 2>/dev/null); xgbf=${xgbf:-None}
  xca=0; [ "$xcf" != None ] && [ -n "$xcf" ] && xca=1
  # Fix (metric collection): warning time on a SINGLE clock = the detector's own observation of
  # the interlock trip (interlock_trip_rel) minus its first cross-channel alarm (xc_first_alarm_rel),
  # both on the detector/operator clock. The physical trip time (interlock_trip_t, from ground
  # truth) stays in its own column; mixing the two clocks previously inflated the warning.
  local itr; itr=$(python3 -c "import json;d=json.load(open('$adir/summary_${tag}.json'));print(d.get('interlock_trip_rel'))" 2>/dev/null); itr=${itr:-None}
  warn=NA
  if [ "$xca" = 1 ] && [ "$itr" != None ] && [ -n "$itr" ]; then
    warn=$(python3 -c "print(round(float('$itr')-float('$xcf'),3))" 2>/dev/null); fi
  liv=$(grep -c ALARM "$adir/liveness_${tag}.log" 2>/dev/null); liv=${liv:-0}
  aarp=$(grep -c ALARM "$adir/antiarp_${tag}.log" 2>/dev/null); aarp=${aarp:-0}
  dpib=$(grep -c BLOCKED "$adir/dpi_${tag}.log" 2>/dev/null); dpib=${dpib:-0}
  local wtrip; wtrip=$(tail -n "+$((wd_off + 1))" "/tmp/wd_${tag}.log" 2>/dev/null | grep -c "SAFETY TRIP"); wtrip=${wtrip:-0}
  rm -f "/tmp/wd_${tag}.log"
  echo "$arm,$t,$sp,$start_cm,$peak,$o95,$o100,$o120,$trip_t,$trip,$wtrip,$xcf,$xca,$warn,$xgbf,$liv,$aarp,$dpib,$lat,$il" | tee -a "$MASTER"
}

# ===================== main =====================
command -v docker >/dev/null || die "docker not available"

if [ "$MODE" = preflight ]; then
  stack_down; bring_up B; preflight; log "preflight-only: done"; exit 0
fi

[ -f "$MASTER" ] || echo "arm,trial,setpoint,start_cm,peak_cm,overflow95,overflow100,overflow120,interlock_trip_t,interlock_tripped,watchdog_trips,xc_first_alarm_rel,xc_alarmed,warning_time_s,xgb_first_alarm_rel,liveness_alarms,antiarp_alarms,dpi_blocked,read_latency_ms,init_target" > "$MASTER"

TRIALS=$N; [ "$MODE" = smoke ] && TRIALS=1
for a in $(echo "$ARMS" | grep -o .); do
  case "$a" in B|N|H) ;; *) continue;; esac
  log "########## ARM $a : fresh stack bring-up ##########"
  stack_down          # Fix B v2: one fresh bring-up per arm (no mid-run netns-sharing recreate)
  bring_up "$a"
  preflight
  log "===== ARM $a : $TRIALS trial(s) ====="
  for t in $(seq 1 "$TRIALS"); do run_trial "$a" "$t"; done
  [ "$a" = H ] && stop_forge
done
log "=== done ($MODE): arms=$ARMS trials=$TRIALS -> $OUT ==="
