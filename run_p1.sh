#!/usr/bin/env bash
set -u
cd ~/ics-mitm-lab || exit 1
OUT=~/ics-mitm-lab/figdata5; mkdir -p "$OUT"
NET=ics-mitm-lab_ics_net
FWC=$(docker ps -qf name=modbusfw | head -1)
FWIP=$(docker inspect -f '{{(index .NetworkSettings.Networks "'"$NET"'").IPAddress}}' "$FWC")
echo "firewall=$FWIP container=$FWC"
docker exec "$FWC" sh -c 'touch /app/KEY' 2>/dev/null
docker stop ics-mitm-lab-hmi-1 >/dev/null; sleep 2
docker network disconnect "$NET" ics-mitm-lab-attacker-1
docker network connect "$NET" ics-mitm-lab-attacker-1 --ip 172.20.0.20; sleep 2
docker compose exec -T plc python3 -c 'from pymodbus.client import ModbusTcpClient as M;c=M("127.0.0.1",port=502,timeout=3);c.connect();c.write_register(4,0);c.close()' 2>/dev/null
echo "[M4] crafted frames from spoofed HMI (.20)" | tee "$OUT/m4_evasion.txt"
docker compose exec -T attacker python3 - "$FWIP" <<'PY' 2>&1 | tee -a "$OUT/m4_evasion.txt"
import socket, sys
FW=sys.argv[1]
def mbap(tid,unit,pdu): return tid.to_bytes(2,'big')+b'\x00\x00'+(len(pdu)+1).to_bytes(2,'big')+bytes([unit])+pdu
def u16(x): return x.to_bytes(2,'big')
frames=[
 ("FC6_write_safety (control, must BLOCK)", mbap(1,1, bytes([0x06])+u16(4)+u16(1))),
 ("FC16_range_1to4_spans_safety (evasion?)", mbap(2,1, bytes([0x10])+u16(1)+u16(4)+bytes([8])+u16(0)+u16(0)+u16(70)+u16(1))),
 ("FC23_write_safety_not_in_allowlist (evasion?)", mbap(3,1, bytes([0x17])+u16(0)+u16(1)+u16(4)+u16(1)+bytes([2])+u16(1))),
 ("FC6_write_safety_wrong_unit=5 (must BLOCK)", mbap(4,5, bytes([0x06])+u16(4)+u16(1))),
]
for name,f in frames:
    try:
        s=socket.create_connection((FW,502),timeout=3); s.sendall(f); r=s.recv(256); s.close()
    except Exception as e: print(f"{name}: ERROR {e}"); continue
    if len(r)>=8:
        fc=r[7]; print(f"{name}: resp_fc=0x{fc:02x} exception_bit={(fc&0x80)!=0}")
    else: print(f"{name}: short/no response len={len(r)}")
PY
echo "--- firewall log (BLOCKED lines) ---" | tee -a "$OUT/m4_evasion.txt"
docker logs "$FWC" --tail 15 2>&1 | grep -i 'blocked\|up :' | tee -a "$OUT/m4_evasion.txt"
echo "(a frame with NO 'BLOCKED' line passed = evasion)" | tee -a "$OUT/m4_evasion.txt"
docker network disconnect "$NET" ics-mitm-lab-attacker-1
docker network connect "$NET" ics-mitm-lab-attacker-1 --ip 172.20.0.30
docker start ics-mitm-lab-hmi-1 >/dev/null; sleep 2
docker exec "$FWC" sh -c 'rm -f /app/KEY' 2>/dev/null
docker compose exec -T plc python3 -c 'from pymodbus.client import ModbusTcpClient as M;c=M("127.0.0.1",port=502,timeout=3);c.connect();c.write_register(4,0);c.close()' 2>/dev/null
echo "[M3] host rule: drop direct PLC:502 except from firewall" | tee "$OUT/m3_close.txt"
sudo iptables -I DOCKER-USER -p tcp -d 172.20.0.10 --dport 502 ! -s "$FWIP" -j DROP 2>/dev/null && echo "rule applied" | tee -a "$OUT/m3_close.txt" || echo "could not apply" | tee -a "$OUT/m3_close.txt"
sleep 1
echo "-- attacker -> PLC .10 direct (expect FAIL) --" | tee -a "$OUT/m3_close.txt"
docker compose exec -T attacker python3 -c "from pymodbus.client import ModbusTcpClient as M
c=M('172.20.0.10',port=502,timeout=3); print('direct_connect_after_close:', c.connect()); c.close()" 2>&1 | tee -a "$OUT/m3_close.txt"
echo "-- HMI -> firewall still works (expect True) --" | tee -a "$OUT/m3_close.txt"
docker compose exec -T hmi python3 -c "from pymodbus.client import ModbusTcpClient as M
c=M('$FWIP',port=502,timeout=3); print('via_fw_ok:', c.connect() and not c.read_holding_registers(0,count=1).isError()); c.close()" 2>&1 | tee -a "$OUT/m3_close.txt"
sudo iptables -D DOCKER-USER -p tcp -d 172.20.0.10 --dport 502 ! -s "$FWIP" -j DROP 2>/dev/null && echo "rule removed" | tee -a "$OUT/m3_close.txt"
echo "[P2] image digests" | tee "$OUT/digests.txt"
docker images --digests | grep -E 'ics-mitm-lab|modbusfw|mtls|REPOSITORY' | tee -a "$OUT/digests.txt"
echo "=== run_p1 done ==="
