#!/usr/bin/env bash
# Phase 2.8 tests 1-3 (crypto identity). Assumes the chained stack is already up
# (run setup_chain.sh first). Raw per-trial logs under figdata11/p28_chain/.
set -u
cd ~/ics-mitm-lab || exit 1
OUT=${OUT:-figdata11/p28_chain}; mkdir -p "$OUT"
N=${N:-10}
ATKC=ics-mitm-lab-attacker-1
# Overridable so the SAME tests run on the before (separate IPs) and after
# (loopback-collapsed) designs. Defaults = before design.
SRV=${SRV:-172.20.0.5}          # TLS entry (before: stunnel-server IP; after: PLC IP)
SRVPORT=${SRVPORT:-5443}
DPI=${DPI:-172.20.0.2}          # network DPI (after: none; probe PLC-netns 1502 instead)
PLC=${PLC:-172.20.0.10}
CB=analysis/phase2/chain28/certs

# stage probe + cert material into the attacker (incl. the HMI IP alias test)
docker exec "$ATKC" sh -c 'mkdir -p /tmp/c28' 2>/dev/null
docker cp analysis/phase2/chain28/p28_probe.py "$ATKC:/tmp/p28_probe.py"
docker cp "$CB/rogue.pem"   "$ATKC:/tmp/c28/rogue.pem"
docker cp "$CB/wrongcn.pem" "$ATKC:/tmp/c28/wrongcn.pem"
docker cp "$CB/hmi.pem"     "$ATKC:/tmp/c28/hmi.pem"
docker cp mtls/certs/ca.pem "$ATKC:/tmp/c28/ca.pem"

probe(){ docker exec "$ATKC" python3 /tmp/p28_probe.py "$SRV" "$SRVPORT" "$1" 2>&1; }

echo "=== TEST 1+2: attacker identity attempts at the TLS entry (n=$N each) ===" | tee "$OUT/identity.txt"
echo "mode,trial,result,detail" > "$OUT/identity.csv"
for mode in nocert rogue wrongcn hmi; do
  for t in $(seq 1 "$N"); do
    line=$(probe "$mode")
    res=$(echo "$line" | grep -o 'RESULT=[a-z]*' | cut -d= -f2)
    det=$(echo "$line" | grep -o 'detail=[^ ]*' | cut -d= -f2-)
    echo "$mode,$t,${res:-err},${det:-na}" >> "$OUT/identity.csv"
  done
  n_reached=$(awk -F, -v m="$mode" '$1==m&&$3=="reached"{c++}END{print c+0}' "$OUT/identity.csv")
  echo "  $mode: reached-PLC $n_reached/$N" | tee -a "$OUT/identity.txt"
done

echo "=== also: attacker direct to DPI and PLC spoofing (expect blocked) ===" | tee -a "$OUT/identity.txt"
echo "target,result" > "$OUT/direct_spoof.csv"
for tgt in "$DPI" "$PLC"; do
  r=$(docker exec "$ATKC" python3 -c "
import socket
s=socket.socket(); s.settimeout(4)
try:
    s.connect(('$tgt',502)); s.sendall(bytes.fromhex('000100000006010300000001')); d=s.recv(64)
    print('reached' if len(d)>=9 and d[7]==3 else 'rejected')
except Exception as e: print('rejected')
finally: s.close()" 2>&1 | tr -d '[:space:]')
  echo "$tgt,$r" >> "$OUT/direct_spoof.csv"
  echo "  attacker->$tgt:502 = $r" | tee -a "$OUT/identity.txt"
done

echo "=== TEST 3: legitimate HMI reads/writes + DPI value checks (n=$N) ===" | tee "$OUT/legit.txt"
echo "case,trial,result" > "$OUT/legit.csv"
for t in $(seq 1 "$N"); do
  # read + in-range pump/valve/setpoint via the HMI tunnel; OOR setpoint must be blocked
  docker exec ics-mitm-lab-hmi-1 python3 -c "
from pymodbus.client import ModbusTcpClient as M
c=M('127.0.0.1',port=502,timeout=5); c.connect()
def ok(r): return (r is not None) and (not r.isError())
rd = ok(c.read_holding_registers(0,count=4))
wv = ok(c.write_register(1,1)) and ok(c.write_register(2,0))     # pump/valve in-range -> pass
sp_in  = ok(c.write_register(3,78))                              # setpoint in bounds -> pass
r_oor  = c.write_register(3,9999)                                # setpoint OOR -> must be blocked (isError)
sp_oor_blocked = (r_oor is None) or r_oor.isError()
c.close()
print('READ', 'pass' if rd else 'fail')
print('WRITE_INRANGE', 'pass' if (wv and sp_in) else 'fail')
print('WRITE_OOR_BLOCKED', 'pass' if sp_oor_blocked else 'fail')
" 2>/dev/null | while read k v; do echo "$k,$t,$v" >> "$OUT/legit.csv"; done
done
for c in READ WRITE_INRANGE WRITE_OOR_BLOCKED; do
  p=$(awk -F, -v k="$c" '$1==k&&$3=="pass"{n++}END{print n+0}' "$OUT/legit.csv")
  echo "  $c: pass $p/$N" | tee -a "$OUT/legit.txt"
done
echo "raw: $OUT/identity.csv, direct_spoof.csv, legit.csv"
