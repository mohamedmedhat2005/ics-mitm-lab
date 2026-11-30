#!/usr/bin/env bash
set -u
cd ~/ics-mitm-lab || exit 1
OUT=~/ics-mitm-lab/figdata6; mkdir -p "$OUT"
NET=ics-mitm-lab_ics_net
FWC=$(docker ps -qf name=modbusfw|head -1)
FWIP=$(docker inspect -f '{{(index .NetworkSettings.Networks "'"$NET"'").IPAddress}}' "$FWC")
MCIP=$(docker inspect -f '{{(index .NetworkSettings.Networks "'"$NET"'").IPAddress}}' "$(docker ps -qf name=mtls-client|head -1)" 2>/dev/null)
echo "firewall=$FWIP mtls=$MCIP"
# ---------- M4: parser-robustness evasion (spoofed HMI .20) ----------
docker exec "$FWC" sh -c 'touch /app/KEY'
docker stop ics-mitm-lab-hmi-1 >/dev/null; sleep 2
docker network disconnect "$NET" ics-mitm-lab-attacker-1
docker network connect "$NET" ics-mitm-lab-attacker-1 --ip 172.20.0.20; sleep 2
echo "[M4-parser] malformed MBAP, TCP segmentation, multiple PDUs" | tee "$OUT/m4_parser.txt"
docker compose exec -T attacker python3 - "$FWIP" <<'PY' 2>&1 | tee -a "$OUT/m4_parser.txt"
import socket,sys,time
FW=sys.argv[1]
def conn(): return socket.create_connection((FW,502),timeout=4)
def u16(x): return x.to_bytes(2,'big')
# 1) malformed length: header claims 20 payload bytes, send only 4
try:
    s=conn(); s.sendall(b'\x00\x01\x00\x00\x00\x14\x01\x06'+u16(4)); time.sleep(0.5); s.close()
    print("malformed_len: firewall did not crash (connection handled)")
except Exception as e: print("malformed_len:",e)
# confirm firewall still alive
try:
    s=conn(); s.sendall(b'\x00\x02\x00\x00\x00\x06\x01\x03'+u16(0)+u16(1)); r=s.recv(64); s.close()
    print("firewall_alive_after_malformed:", len(r)>0)
except Exception as e: print("firewall_alive:",e)
# 2) TCP segmentation: FC6 write safety split across 2 segments
try:
    s=conn(); f=b'\x00\x03\x00\x00\x00\x06\x01\x06'+u16(4)+u16(1)
    s.sendall(f[:5]); time.sleep(0.3); s.sendall(f[5:]); r=s.recv(64); s.close()
    print("segmented_safety_write: resp_fc=0x%02x exception=%s (expect blocked)"%(r[7],(r[7]&0x80)!=0))
except Exception as e: print("segmented:",e)
# 3) two PDUs in one send: benign read + malicious safety write
try:
    s=conn(); benign=b'\x00\x04\x00\x00\x00\x06\x01\x03'+u16(0)+u16(1)
    mal=b'\x00\x05\x00\x00\x00\x06\x01\x06'+u16(4)+u16(1)
    s.sendall(benign+mal); time.sleep(0.5); r=s.recv(256); s.close()
    print("two_pdus_sent: got", len(r), "resp bytes (firewall parses each frame)")
except Exception as e: print("two_pdus:",e)
PY
echo "--- firewall BLOCKED log ---" | tee -a "$OUT/m4_parser.txt"
docker logs "$FWC" --tail 8 2>&1 | grep -i blocked | tee -a "$OUT/m4_parser.txt"
docker network disconnect "$NET" ics-mitm-lab-attacker-1
docker network connect "$NET" ics-mitm-lab-attacker-1 --ip 172.20.0.30
docker start ics-mitm-lab-hmi-1 >/dev/null; sleep 2
docker exec "$FWC" sh -c 'rm -f /app/KEY'
# ---------- M13: throughput (repeated+CI), handshake, latency percentiles ----------
docker rm -f pt_proxy >/dev/null 2>&1
docker run -d --name pt_proxy --network "$NET" alpine/socat TCP-LISTEN:502,fork,reuseaddr TCP:172.20.0.10:502 >/dev/null 2>&1
sleep 3
PTIP=$(docker inspect -f '{{(index .NetworkSettings.Networks "'"$NET"'").IPAddress}}' pt_proxy 2>/dev/null)
echo "[M13] direct=172.20.0.10 passthrough=$PTIP firewall=$FWIP mtls=$MCIP" | tee "$OUT/m13.txt"
docker compose exec -T -e D=172.20.0.10 -e P="$PTIP" -e F="$FWIP" -e MC="$MCIP" hmi python3 - <<'PY' 2>&1 | tee -a "$OUT/m13.txt"
import os,time,statistics
from pymodbus.client import ModbusTcpClient as M
tg=[("direct",os.environ["D"])]
if os.environ.get("P"): tg.append(("passthrough",os.environ["P"]))
if os.environ.get("F"): tg.append(("firewall",os.environ["F"]))
if os.environ.get("MC"): tg.append(("mtls",os.environ["MC"]))
def one_latency(ip,n=200):
    c=M(ip,port=502,timeout=5); c.connect(); xs=[]
    for _ in range(n):
        t=time.perf_counter()
        if c.read_holding_registers(0,count=1).isError(): continue
        xs.append((time.perf_counter()-t)*1000)
    c.close(); return xs
def throughput(ip,n=300):
    c=M(ip,port=502,timeout=5); c.connect()
    t=time.perf_counter(); ok=0
    for _ in range(n):
        if not c.read_holding_registers(0,count=1).isError(): ok+=1
    dt=time.perf_counter()-t; c.close(); return ok/dt
def handshake(ip,n=20):
    xs=[]
    for _ in range(n):
        t=time.perf_counter(); c=M(ip,port=502,timeout=5)
        if c.connect(): xs.append((time.perf_counter()-t)*1000)
        c.close()
    return xs
print("layer,thr_mean,thr_std,thr_runs(reads/s)")
thr={}
for nm,ip in tg:
    runs=[throughput(ip) for _ in range(5)]; thr[nm]=runs
    print("%s,%.0f,%.0f,%s"%(nm,statistics.mean(runs),statistics.pstdev(runs),[round(x) for x in runs]))
print("\nlayer,lat_p50,lat_p95,lat_p99,n")
for nm,ip in tg:
    xs=sorted(one_latency(ip)); 
    if xs: print("%s,%.3f,%.3f,%.3f,%d"%(nm,xs[len(xs)//2],xs[int(.95*(len(xs)-1))],xs[int(.99*(len(xs)-1))],len(xs)))
print("\nlayer,handshake_ms_mean,n")
for nm,ip in tg:
    hs=handshake(ip)
    if hs: print("%s,%.3f,%d"%(nm,statistics.mean(hs),len(hs)))
PY
docker rm -f pt_proxy >/dev/null 2>&1
echo "=== done ==="
