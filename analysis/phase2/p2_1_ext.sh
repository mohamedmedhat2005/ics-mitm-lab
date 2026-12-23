#!/usr/bin/env bash
# Phase 2.1 EXTENSION: integrated ADAPTIVE FDI campaign with
#   (a) PLC:502 port-lock  -> only loopback + DPI firewall + mTLS server may
#       reach the PLC; every other source (incl. the attacker) is DROPped, and
#   (b) the HMI re-pointed through the DPI firewall (PLC_TARGET=172.20.0.2),
#       so legitimate control stays available while direct PLC access is denied.
#
# The adaptive attacker (fdi_adaptive.py, ADAPTIVE=1) overflows the tank by
# opening its OWN Modbus connection to PLC:502 and forcing REG_PUMP=1
# (force_pump). Under the port-lock that connection is dropped, so the actuation
# arm of the attack is cut. This measures peak tank level / overflow per trial.
#
# Compare against figdata11/p25_integrated (no port-lock): adaptive -> 30/30 overflow.
#
# Port-lock rules are applied INSIDE the PLC network namespace using the
# attacker image joined to that namespace (docker-netns method, no host sudo),
# because same-bridge container traffic bypasses DOCKER-USER.
set -u
cd ~/ics-mitm-lab || exit 1
ROOT=~/ics-mitm-lab
OUT="$ROOT/figdata11/p21_ext"; mkdir -p "$OUT"
SUM="$OUT/p21_ext.csv"
N=${N:-30}
WIN=${WIN:-45}
NET=ics-mitm-lab_ics_net
PLC=172.20.0.10
PLCC=ics-mitm-lab-plc-1
ATKC=ics-mitm-lab-attacker-1

ipof () { docker inspect -f '{{(index .NetworkSettings.Networks "'"$NET"'").IPAddress}}' "$1" 2>/dev/null; }
FWC=$(docker ps --format '{{.Names}}' | grep -m1 modbusfw)
MSC=$(docker ps --format '{{.Names}}' | grep -m1 mtls-server)
FWIP=$(ipof "$FWC"); MSIP=$( [ -n "$MSC" ] && ipof "$MSC" )
echo "[p21] FWIP=$FWIP MSIP=${MSIP:-none} N=$N WIN=$WIN"
[ -z "$FWIP" ] && { echo "ERROR: firewall not running"; exit 1; }

NS="docker run --rm --network container:$PLCC --cap-add NET_ADMIN ics-mitm-lab-attacker"

reset_tank () {  # drain to a low, safe level through loopback, then release valve
  docker exec "$PLCC" python3 -c '
from pymodbus.client import ModbusTcpClient as M; import time
c=M("127.0.0.1",port=502,timeout=3); c.connect()
c.write_register(1,0); c.write_register(2,1)      # pump off, drain open
for _ in range(80):
    lvl=c.read_holding_registers(0,count=1).registers[0]
    if lvl<=55: break
    time.sleep(0.2)
c.write_register(2,0); c.close()' >/dev/null 2>&1
}

cleanup () {
  echo "[cleanup] stopping attacker/sampler, removing port-lock, restoring HMI"
  docker exec "$ATKC" sh -c '[ -f /tmp/fdi.pid ] && kill $(cat /tmp/fdi.pid) 2>/dev/null; rm -f /tmp/fdi.pid' 2>/dev/null
  docker exec "$ATKC" sh -c 'pkill -f fdi_adaptive 2>/dev/null' 2>/dev/null
  # clear any ARP poisoning residue by restoring correct entries is unnecessary:
  # attacker stops sending, caches re-learn; we just drop the rules.
  $NS iptables -D INPUT -p tcp --dport 502 -j PLC502 2>/dev/null
  $NS iptables -F PLC502 2>/dev/null; $NS iptables -X PLC502 2>/dev/null
  # restore HMI to direct-to-PLC (base compose, no override)
  docker compose -f docker-compose.yml up -d hmi >/dev/null 2>&1
  reset_tank
  echo "[cleanup] done"
}
trap cleanup EXIT

# --- 0. stage the loopback sampler inside the PLC ---
docker cp analysis/phase2/samp_interlock.py "$PLCC":/app/samp.py
docker exec "$PLCC" test -f /app/samp.py || { echo "ERROR: sampler staging failed"; exit 1; }

# --- 1. re-point HMI through the DPI firewall ---
echo "[setup] bringing HMI up pointed at firewall ($FWIP)"
docker compose -f docker-compose.yml -f analysis/phase2/dc.p21.yml up -d hmi >/dev/null 2>&1
sleep 8

# --- 2. apply the PLC:502 port-lock in the PLC netns ---
echo "[setup] applying port-lock (allow lo + $FWIP + ${MSIP:-none}; DROP rest)"
$NS iptables -N PLC502 2>/dev/null
$NS iptables -F PLC502
$NS iptables -A PLC502 -i lo -j ACCEPT
$NS iptables -A PLC502 -s "$FWIP" -j ACCEPT
[ -n "${MSIP:-}" ] && $NS iptables -A PLC502 -s "$MSIP" -j ACCEPT
$NS iptables -A PLC502 -j DROP
$NS iptables -I INPUT -p tcp --dport 502 -j PLC502
$NS iptables -S PLC502

# --- 3. setup verification: attacker blocked, HMI-via-FW control alive ---
echo "[verify] attacker->PLC direct write (expect CONNECT_FAILED):"
docker exec "$ATKC" python3 -c '
from pymodbus.client import ModbusTcpClient as M
c=M("172.20.0.10",port=502,timeout=3,retries=0)
print("  ", "CONNECT_FAILED" if not c.connect() else "CONNECTED(unexpected)"); c.close()'
sleep 6
echo "[verify] HMI-via-firewall control, level samples (expect bounded <100):"
docker exec "$PLCC" python3 -c '
from pymodbus.client import ModbusTcpClient as M; import time
c=M("127.0.0.1",port=502,timeout=3); c.connect()
for _ in range(5):
    print("   level", c.read_holding_registers(0,count=1).registers[0]); time.sleep(1)
c.close()'

# --- 4. per-trial adaptive campaign ---
echo "netem,mode,trial,peak_cm,overflow100,overflow120,attacker_blocked" > "$SUM"
for i in $(seq 1 "$N"); do
  # per-trial: confirm the attacker actuation channel is still blocked
  blk=$(docker exec "$ATKC" python3 -c '
from pymodbus.client import ModbusTcpClient as M
c=M("172.20.0.10",port=502,timeout=2,retries=0)
print("1" if not c.connect() else "0"); c.close()' 2>/dev/null | tr -d "[:space:]")

  # start loopback sampler in the PLC
  docker exec -d "$PLCC" sh -c "python3 /app/samp.py $WIN"
  # launch the adaptive attack (force_pump + ARP replay)
  docker exec -d "$ATKC" sh -c 'cd /app && ADAPTIVE=1 python3 fdi_adaptive.py > /tmp/fdi.log 2>&1 & echo $! > /tmp/fdi.pid'
  sleep "$WIN"
  # stop the attack
  docker exec "$ATKC" sh -c '[ -f /tmp/fdi.pid ] && kill $(cat /tmp/fdi.pid) 2>/dev/null; rm -f /tmp/fdi.pid' 2>/dev/null
  sleep 2
  # harvest raw sampler trace
  docker cp "$PLCC":/tmp/samp.csv "$OUT/adaptive_${i}.csv" >/dev/null 2>&1
  peak=$(awk -F, 'BEGIN{m=0}{if($2+0>m)m=$2+0}END{print m+0}' "$OUT/adaptive_${i}.csv" 2>/dev/null)
  [ -z "$peak" ] && peak=0
  o100=$([ "$peak" -ge 100 ] && echo 1 || echo 0)
  o120=$([ "$peak" -ge 120 ] && echo 1 || echo 0)
  echo "clean,adaptive_portlock,$i,$peak,$o100,$o120,$blk" | tee -a "$SUM"
  reset_tank
done

echo "===== 2.1 EXT SUMMARY ====="
awk -F, 'NR>1{n++; s+=$4; if($5)o100++; if($6)o120++; if($7)blk++}
END{printf "  n=%d  mean_peak=%.1f  overflow100=%d/%d  overflow120=%d/%d  attacker_blocked=%d/%d\n",
n,s/n,o100,n,o120,n,blk,n}' "$SUM"
echo "raw per-trial samplers: $OUT/adaptive_<trial>.csv"
