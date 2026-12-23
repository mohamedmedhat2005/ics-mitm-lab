#!/usr/bin/env bash
# Port-restriction test: allow PLC:502 only from loopback (interlock),
# the DPI firewall and the mTLS server; everything else is dropped.
# Rules are applied inside the PLC network namespace (host iptables via
# nsenter), because same-bridge container traffic bypasses DOCKER-USER.
set -u
cd ~/ics-mitm-lab || exit 1
OUT=~/ics-mitm-lab/figdata10; mkdir -p "$OUT"; LOG="$OUT/portlock.txt"; : > "$LOG"
NET=ics-mitm-lab_ics_net
PLC=172.20.0.10
N=${N:-5}
say () { echo "$*" | tee -a "$LOG"; }

ipof () { docker inspect -f '{{(index .NetworkSettings.Networks "'"$NET"'").IPAddress}}' "$1" 2>/dev/null; }
FWC=$(docker ps --format '{{.Names}}' | grep -m1 modbusfw)
MSC=$(docker ps --format '{{.Names}}' | grep -m1 mtls-server)
MCC=$(docker ps --format '{{.Names}}' | grep -m1 mtls-client)
PLCC=$(docker ps --format '{{.Names}}' | grep -m1 -- '-plc-')
[ -z "$FWC" ] && { say "ERROR: firewall container not running (start modbusfw overlay)"; exit 1; }
[ -z "$PLCC" ] && { say "ERROR: plc container not running"; exit 1; }
FWIP=$(ipof "$FWC"); MSIP=$( [ -n "$MSC" ] && ipof "$MSC" ); MCIP=$( [ -n "$MCC" ] && ipof "$MCC" )
PID=$(docker inspect -f '{{.State.Pid}}' "$PLCC")
say "[portlock] $(date -Is)  plc=$PLCC pid=$PID  FWIP=$FWIP  MSIP=${MSIP:-none}  MCIP=${MCIP:-none}  N=$N"
[ -z "$FWIP" ] && { say "ERROR: firewall has no IP on $NET"; exit 1; }

# Same PLC netns either way: host iptables via nsenter if sudo works without a
# password, otherwise the attacker image's iptables joined to the PLC netns.
if sudo -n true 2>/dev/null; then
  NS="sudo nsenter -t $PID -n"; NSMODE=nsenter
else
  NS="docker run --rm --network container:$PLCC --cap-add NET_ADMIN ics-mitm-lab-attacker"; NSMODE=docker-netns
fi
say "[portlock] rule method: $NSMODE"
cleanup () {
  $NS iptables -D INPUT -p tcp --dport 502 -j PLC502 2>/dev/null
  $NS iptables -F PLC502 2>/dev/null; $NS iptables -X PLC502 2>/dev/null
  say "[cleanup] rules removed"
}
trap cleanup EXIT

# Reset tank to a safe state through loopback before testing.
docker compose exec -T plc python3 -c 'from pymodbus.client import ModbusTcpClient as M;c=M("127.0.0.1",port=502,timeout=3);c.connect();c.write_register(1,0);c.write_register(4,0);c.close()' >/dev/null 2>&1

$NS iptables -N PLC502 2>/dev/null
$NS iptables -F PLC502
$NS iptables -A PLC502 -i lo -j ACCEPT
$NS iptables -A PLC502 -s "$FWIP" -j ACCEPT
[ -n "${MSIP:-}" ] && $NS iptables -A PLC502 -s "$MSIP" -j ACCEPT
$NS iptables -A PLC502 -j DROP
$NS iptables -I INPUT -p tcp --dport 502 -j PLC502
say "--- rules in PLC namespace ---"; $NS iptables -S PLC502 | tee -a "$LOG"

probe () {  # container target op label ; op = read | write
  docker compose exec -T "$1" python3 - "$2" "$3" "$4" <<'PY' 2>&1 | tee -a "$LOG"
import sys
from pymodbus.client import ModbusTcpClient as M
ip,op,label=sys.argv[1],sys.argv[2],sys.argv[3]
c=M(ip,port=502,timeout=3,retries=0)
if not c.connect():
    print(f"{label}: CONNECT_FAILED"); sys.exit(0)
try:
    r=c.read_holding_registers(0,count=1) if op=="read" else c.write_register(1,1)
    print(f"{label}: connected isError={r.isError()}")
except Exception as e:
    print(f"{label}: connected EXC={type(e).__name__}")
c.close()
PY
}

for i in $(seq 1 "$N"); do
  say "=== round $i ==="
  probe attacker "$PLC"  write "attacker->PLC direct write (expect CONNECT_FAILED)"
  probe attacker "$FWIP" write "attacker->firewall write (expect isError=True)"
  probe hmi      "$FWIP" read  "hmi->firewall read (expect isError=False)"
  probe hmi      "$PLC"  read  "hmi->PLC direct read (expect CONNECT_FAILED)"
  [ -n "${MCIP:-}" ] && probe hmi "$MCIP" read "hmi->mtls-client read (expect isError=False)"
  docker compose exec -T ids python3 -c 'from pymodbus.client import ModbusTcpClient as M;c=M("172.20.0.10",port=502,timeout=3,retries=0);ok=c.connect() and not c.read_holding_registers(0,count=1).isError();print("interlock(ids ns)->PLC read (expect True):",ok);c.close()' 2>&1 | tee -a "$LOG"
  docker compose exec -T plc python3 -c 'from pymodbus.client import ModbusTcpClient as M;c=M("127.0.0.1",port=502,timeout=3);c.connect();c.write_register(1,0);c.close()' >/dev/null 2>&1
done
say "--- DROP counter ---"; $NS iptables -L PLC502 -v -n | tee -a "$LOG"
say "=== done: $LOG ==="
