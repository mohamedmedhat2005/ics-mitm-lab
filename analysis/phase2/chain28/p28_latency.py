#!/usr/bin/env python3
# Phase 2.8 TEST 5 - latency/throughput of one path, same method as figdata6/m13.
# Run inside a container (e.g. the HMI) via docker exec. argv: <label> <ip>
import sys, time, statistics
from pymodbus.client import ModbusTcpClient as M

label, ip = sys.argv[1], sys.argv[2]


def one_latency(n=200):
    c = M(ip, port=502, timeout=5); c.connect(); xs = []
    for _ in range(n):
        t = time.perf_counter()
        if c.read_holding_registers(0, count=1).isError():
            continue
        xs.append((time.perf_counter() - t) * 1000)
    c.close(); return xs


def throughput(n=300):
    c = M(ip, port=502, timeout=5); c.connect()
    t = time.perf_counter(); ok = 0
    for _ in range(n):
        if not c.read_holding_registers(0, count=1).isError():
            ok += 1
    dt = time.perf_counter() - t; c.close(); return ok / dt if dt else 0


def handshake(n=20):
    xs = []
    for _ in range(n):
        t = time.perf_counter(); c = M(ip, port=502, timeout=5)
        if c.connect():
            xs.append((time.perf_counter() - t) * 1000)
        c.close()
    return xs


def pct(xs, p):
    if not xs:
        return float("nan")
    xs = sorted(xs); k = max(0, min(len(xs) - 1, int(round(p / 100 * (len(xs) - 1)))))
    return xs[k]


lat = one_latency(); thr = [throughput() for _ in range(5)]; hs = handshake()
print(f"{label},{ip},{statistics.mean(thr):.0f},{statistics.pstdev(thr):.0f},"
      f"{pct(lat,50):.3f},{pct(lat,95):.3f},{pct(lat,99):.3f},{len(lat)},"
      f"{statistics.mean(hs) if hs else float('nan'):.3f},{len(hs)}")
