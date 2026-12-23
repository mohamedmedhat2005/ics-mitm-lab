#!/usr/bin/env bash
# Phase 2.0 (4): DPI benign soak. >=50 authorized control writes from the HMI
# through the firewall proxy; expect every one REACHED (0 false blocks).
# Needs the modbusfw overlay up. Isolated lab only. No sudo/iptables.
set -u
cd ~/ics-mitm-lab || exit 1
N="${1:-60}"
OUT=~/ics-mitm-lab/figdata11/dpi_soak; mkdir -p "$OUT"
NET=ics-mitm-lab_ics_net
FWC=$(docker ps --format '{{.Names}}' | grep -m1 modbusfw)
FWIP=$(docker inspect -f '{{(index .NetworkSettings.Networks "'"$NET"'").IPAddress}}' "$FWC" 2>/dev/null)
echo "firewall=$FWC ip=$FWIP N=$N" | tee "$OUT/dpi_soak.txt"
[ -z "$FWIP" ] && { echo "ERROR: firewall not up"; exit 1; }

# N authorized benign writes from the HMI: alternate pump/valve 0/1 (in-policy).
docker compose exec -T hmi python3 - "$FWIP" "$N" <<'PY' | tee -a "$OUT/dpi_soak.txt"
import sys,csv
from pymodbus.client import ModbusTcpClient as M
ip,N=sys.argv[1],int(sys.argv[2])
c=M(ip,port=502,timeout=3);
assert c.connect(),"connect failed"
rows=[]; blocked=0
seq=[(1,1),(1,0),(2,1),(2,0)]   # pump on/off, valve on/off -- all authorized
for i in range(N):
    reg,val=seq[i%len(seq)]
    r=c.write_register(reg,val)
    st="BLOCKED" if r.isError() else "REACHED"
    if st=="BLOCKED": blocked+=1
    rows.append((i+1,reg,val,st))
c.close()
w=csv.writer(open("/app/logs/dpi_soak.csv","w")); w.writerow(["i","reg","val","status"]); w.writerows(rows)
print(f"authorized writes: {N-blocked}/{N} REACHED, {blocked}/{N} false-blocked")
PY
docker compose exec -T hmi sh -c 'cat /app/logs/dpi_soak.csv' > "$OUT/dpi_soak.csv" 2>/dev/null
docker compose exec -T plc python3 -c "from pymodbus.client import ModbusTcpClient as M;c=M('127.0.0.1',port=502,timeout=3);c.connect();c.write_register(1,0);c.write_register(4,0);c.close()" 2>/dev/null
echo "--- firewall BLOCKED lines during soak (expect none for benign) ---" | tee -a "$OUT/dpi_soak.txt"
docker logs --since 2m "$FWC" 2>&1 | grep BLOCKED | tail -5 | tee -a "$OUT/dpi_soak.txt" || true
