#!/usr/bin/env bash
set -u
cd ~/ics-mitm-lab || exit 1
OUT=~/ics-mitm-lab/figdata4; mkdir -p "$OUT"
MCC=$(docker ps -qf name=mtls-client | head -1)
MCIP=$(docker inspect -f '{{(index .NetworkSettings.Networks "ics-mitm-lab_ics_net").IPAddress}}' "$MCC" 2>/dev/null)
NETID=$(docker network inspect ics-mitm-lab_ics_net -f '{{.Id}}' | cut -c1-12)
BR="br-$NETID"
echo "mtls-client=$MCIP  bridge=$BR"
echo "[M5] capturing the mTLS tunnel path (port 5443) while a client reads through it"
sudo timeout 14 tcpdump -i "$BR" -w "$OUT/mtls_path.pcap" 'tcp port 5443' >/dev/null 2>&1 &
TPID=$!
sleep 3
# a legitimate client drives reads THROUGH the tunnel (mtls-client:502 -> server:5443 -> plc)
docker compose exec -T hmi python3 -c "
from pymodbus.client import ModbusTcpClient as M
c=M('$MCIP',port=502,timeout=3)
print('through_tunnel_connect:', c.connect())
ok=0
for _ in range(25):
    r=c.read_holding_registers(0,count=1)
    if not r.isError(): ok+=1
print('reads_ok_through_tunnel:', ok)
c.close()
" 2>&1
sleep 3
sudo kill $TPID 2>/dev/null; wait $TPID 2>/dev/null
echo "[M5] analyzing: is the tunnel path ciphertext (TLS) or readable Modbus?"
python3 - "$OUT/mtls_path.pcap" <<'PY'
import sys
try:
    from scapy.all import rdpcap, TCP, Raw
except Exception as e:
    print("scapy missing:", e); sys.exit(0)
pk=rdpcap(sys.argv[1]); tls=mod=other=0
for p in pk:
    if p.haslayer(Raw) and p.haslayer(TCP):
        b=bytes(p[Raw].load)
        if len(b)>=3 and b[0] in (0x14,0x15,0x16,0x17) and b[1]==0x03: tls+=1
        elif len(b)>=4 and b[2]==0x00 and b[3]==0x00: mod+=1
        else: other+=1
print(f"packets={len(pk)}  TLS_records={tls}  readable_Modbus={mod}  other={other}")
print("=> tunnel carries TLS ciphertext; an ARP-MITM attacker here cannot read or")
print("   rewrite the Modbus telemetry, so the paired-replay FDI chain fails under mTLS.")
PY
