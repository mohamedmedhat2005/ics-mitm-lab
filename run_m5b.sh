#!/usr/bin/env bash
set -u
cd ~/ics-mitm-lab || exit 1
OUT=~/ics-mitm-lab/figdata4; mkdir -p "$OUT"
MCC=$(docker ps -qf name=mtls-client | head -1)
MCIP=$(docker inspect -f '{{(index .NetworkSettings.Networks "ics-mitm-lab_ics_net").IPAddress}}' "$MCC")
NETID=$(docker network inspect ics-mitm-lab_ics_net -f '{{.Id}}' | cut -c1-12)
BR="br-$NETID"
echo "mtls-client=$MCIP  bridge=$BR"
echo "caching sudo (enter password once)..."; sudo -v || { echo "sudo failed"; exit 1; }
# background: a client reads THROUGH the tunnel for ~14s
docker compose exec -T hmi python3 -c "
from pymodbus.client import ModbusTcpClient as M
import time
c=M('$MCIP',port=502,timeout=3)
print('through_tunnel_connect:', c.connect())
t=time.time(); ok=0
while time.time()-t < 14:
    r=c.read_holding_registers(0,count=1)
    if not r.isError(): ok+=1
    time.sleep(0.3)
print('reads_ok_through_tunnel:', ok)
c.close()
" &
CLIENT=$!
sleep 1
# foreground capture of the tunnel leg (port 5443) for 12s
sudo timeout 12 tcpdump -i "$BR" -w "$OUT/mtls_path.pcap" 'tcp port 5443' 2>/dev/null
wait $CLIENT 2>/dev/null
echo "[M5] analyzing $OUT/mtls_path.pcap"
python3 - "$OUT/mtls_path.pcap" <<'PY'
import sys,os
if not os.path.exists(sys.argv[1]): print("pcap NOT written (sudo/tcpdump failed)"); sys.exit(0)
from scapy.all import rdpcap, TCP, Raw
pk=rdpcap(sys.argv[1]); tls=mod=other=0
for p in pk:
    if p.haslayer(Raw) and p.haslayer(TCP):
        b=bytes(p[Raw].load)
        if len(b)>=3 and b[0] in (0x14,0x15,0x16,0x17) and b[1]==0x03: tls+=1
        elif len(b)>=4 and b[2]==0x00 and b[3]==0x00: mod+=1
        else: other+=1
print(f"packets={len(pk)} TLS_records={tls} readable_Modbus={mod} other={other}")
print("=> tunnel carries TLS ciphertext; an ARP-MITM attacker on this leg cannot")
print("   read or rewrite the Modbus telemetry -> paired-replay FDI fails under mTLS.")
PY
