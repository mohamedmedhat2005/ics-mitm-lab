import sys; sys.path.insert(0, "/app")
import os, time, datetime
from shared.config import PLC_IP

# ---- Anti-ARP monitor ----
# Watches the local ARP table for the two classic spoofing signatures:
#   (1) a known IP's MAC changing under it, and
#   (2) one MAC claimed by two different IPs (a man-in-the-middle).
# During the attacker's ARP poisoning the PLC's entry flips to the attacker's
# MAC, which trips signature (1).
os.makedirs("/app/logs", exist_ok=True)
def log(msg):
    ts = datetime.datetime.now().isoformat()
    line = f"{ts}  ANTI-ARP  {msg}"
    print(line, flush=True)
    with open("/app/logs/antiarp.log", "a") as f:
        f.write(line + "\n")

def arp_table():
    m = {}
    try:
        with open("/proc/net/arp") as f:
            next(f)
            for ln in f:
                p = ln.split()
                if len(p) >= 4 and p[3] != "00:00:00:00:00:00":
                    m[p[0]] = p[3]
    except Exception:
        pass
    return m

baseline = {}
alerted = set()
log(f"monitoring ARP table (watching {PLC_IP})")
while True:
    t = arp_table()
    for ip, mac in t.items():
        if ip in baseline and baseline[ip] != mac and ip not in alerted:
            log(f"ALARM ARP SPOOF: {ip} MAC changed {baseline[ip]} -> {mac}")
            alerted.add(ip)
        baseline.setdefault(ip, mac)
    seen = {}
    for ip, mac in t.items():
        if mac in seen and seen[mac] != ip and mac not in alerted:
            log(f"ALARM ARP SPOOF: MAC {mac} shared by {seen[mac]} and {ip}")
            alerted.add(mac)
        seen[mac] = ip
    time.sleep(1)
