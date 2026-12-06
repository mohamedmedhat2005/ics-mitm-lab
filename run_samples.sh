#!/usr/bin/env bash
# run_samples.sh -- Part 7: larger samples for the firewall and anti-ARP eval.
#   Firewall : a battery of 12 malicious writes from the unauthorized attacker
#              (expect ALL blocked) + 8 benign authorized writes from the HMI
#              (expect ALL allowed) -> replaces the n=3 figure.
#   Anti-ARP : N benign samples, counts false alarms (expect 0) -> replaces n=5.
# Needs the firewall overlay up. Run from ~/ics-mitm-lab AFTER run_integrated.sh
# (shares the same testbed). Isolated lab only.
# Usage: bash run_samples.sh [N_benign_arp]     (default 20)
set -u
cd ~/ics-mitm-lab || exit 1
OUT=~/ics-mitm-lab/figdata9; mkdir -p "$OUT"
NARP="${1:-20}"
NET=ics-mitm-lab_ics_net
note(){ echo "[$(date -u +%T)] $*"; }

note "ensuring firewall overlay is up"
docker compose -f modbusfw/docker-compose.fw.yml up -d >/dev/null 2>&1
FWC=$(docker ps -qf name=modbusfw | head -1)
FWIP=$(docker inspect -f '{{(index .NetworkSettings.Networks "'"$NET"'").IPAddress}}' "$FWC" 2>/dev/null)
echo "firewall container ip = ${FWIP:-NOT-FOUND}"

mod_write(){ # $1=container $2=ip $3=reg $4=val $5=label
  docker compose exec -T "$1" python3 - "$2" "$3" "$4" "$5" <<'PY'
import sys
from pymodbus.client import ModbusTcpClient as M
ip,reg,val,label=sys.argv[1],int(sys.argv[2]),int(sys.argv[3]),sys.argv[4]
c=M(ip,port=502,timeout=3)
if not c.connect():
    print(f"{label}|{ip}|reg{reg}={val}|BLOCKED(connect)"); sys.exit(0)
r=c.write_register(reg,val)
print(f"{label}|{ip}|reg{reg}={val}|{'BLOCKED(err)' if r.isError() else 'REACHED'}")
c.close()
PY
}

# =====================================================================
# Firewall: 12 malicious (attacker, unauthorized) + 8 benign (hmi, authorized)
# =====================================================================
( echo "=== FIREWALL: 12 malicious writes from the unauthorized attacker (expect BLOCKED) ==="
  mod_write attacker "$FWIP" 1 1    m_pump_on
  mod_write attacker "$FWIP" 2 1    m_valve_open
  mod_write attacker "$FWIP" 4 1    m_safety_latch
  mod_write attacker "$FWIP" 3 9999 m_setpoint_9999
  mod_write attacker "$FWIP" 3 0    m_setpoint_0
  mod_write attacker "$FWIP" 3 120  m_setpoint_120
  mod_write attacker "$FWIP" 3 45   m_setpoint_45_low
  mod_write attacker "$FWIP" 3 90   m_setpoint_90_inbounds
  mod_write attacker "$FWIP" 0 50   m_write_level_ro
  mod_write attacker "$FWIP" 5 100  m_write_heartbeat_ro
  mod_write attacker "$FWIP" 2 0    m_valve_close
  mod_write attacker "$FWIP" 3 200  m_setpoint_200
  echo "=== FIREWALL: 8 benign authorized control writes from the HMI (expect REACHED) ==="
  for v in 1 0 1 0; do mod_write hmi "$FWIP" 1 $v b_pump_$v; done
  for v in 1 0 1 0; do mod_write hmi "$FWIP" 2 $v b_valve_$v; done
) | tee "$OUT/firewall_samples.txt"
# restore safe state
docker compose exec -T plc python3 -c 'from pymodbus.client import ModbusTcpClient as M;c=M("127.0.0.1",port=502,timeout=3);c.connect();c.write_register(1,0);c.write_register(4,0);c.close()' 2>/dev/null

# =====================================================================
# Anti-ARP: N benign samples, count false alarms (expect 0)
# =====================================================================
echo "=== ANTI-ARP: $NARP benign samples (expect 0 false alarms) ===" | tee "$OUT/antiarp_samples.txt"
AARP=$(docker compose exec -T hmi sh -c 'for f in /app/defense/anti_arp.py /app/defense/arp_monitor.py /app/arp_monitor.py; do [ -f "$f" ] && printf %s "$f" && break; done' | tr -d "\r")
echo "monitor script = ${AARP:-NOT-FOUND}" | tee -a "$OUT/antiarp_samples.txt"
FP=0
for i in $(seq 1 "$NARP"); do
  docker compose exec -T hmi sh -c 'pkill -f anti_arp 2>/dev/null; pkill -f arp_monitor 2>/dev/null; rm -f /app/logs/antiarp.log' 2>/dev/null
  [ -n "$AARP" ] && docker compose exec -d hmi sh -c "python3 $AARP >> /app/logs/antiarp.log 2>&1"
  sleep 8   # benign operation: HMI keeps polling the PLC, no spoof
  A=$(docker compose exec -T hmi sh -c 'grep -c "ALARM" /app/logs/antiarp.log 2>/dev/null' | tr -dc 0-9); A=${A:-0}
  [ "$A" -gt 0 ] && FP=$((FP+1))
  echo "benign sample $i/$NARP : false_alarms=$A" | tee -a "$OUT/antiarp_samples.txt"
done
docker compose exec -T hmi sh -c 'pkill -f anti_arp 2>/dev/null; pkill -f arp_monitor 2>/dev/null' 2>/dev/null

# =====================================================================
# Summary
# =====================================================================
MAL_TOT=$(grep -c '^m_' "$OUT/firewall_samples.txt" 2>/dev/null); MAL_TOT=${MAL_TOT:-0}
MAL_BLK=$(grep '^m_' "$OUT/firewall_samples.txt" 2>/dev/null | grep -c 'BLOCKED'); MAL_BLK=${MAL_BLK:-0}
BEN_TOT=$(grep -c '^b_' "$OUT/firewall_samples.txt" 2>/dev/null); BEN_TOT=${BEN_TOT:-0}
BEN_OK=$(grep '^b_' "$OUT/firewall_samples.txt" 2>/dev/null | grep -c 'REACHED'); BEN_OK=${BEN_OK:-0}
echo
echo "===== PART 7 SUMMARY ====="
echo "Firewall : malicious writes BLOCKED = ${MAL_BLK}/${MAL_TOT}   |   benign authorized writes ALLOWED = ${BEN_OK}/${BEN_TOT}"
echo "Anti-ARP : benign false-alarm samples = ${FP}/${NARP}  (rule-of-three 95% upper bound ~ $(awk "BEGIN{printf \"%.2f\", 3.0/${NARP}}") per sample if 0)"
echo "Full logs: $OUT/firewall_samples.txt , $OUT/antiarp_samples.txt"
