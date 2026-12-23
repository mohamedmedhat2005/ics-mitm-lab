#!/usr/bin/env python3
# Phase 2.4 sampler - runs inside the PLC via loopback (same clock). 10 Hz.
# writes: t_rel, max(primary,redundant), pump, safety
import sys, time
from pymodbus.client import ModbusTcpClient
win = float(sys.argv[1]) if len(sys.argv) > 1 else 24.0
c = ModbusTcpClient("127.0.0.1", port=502, timeout=2); c.connect()
f = open("/tmp/samp.csv", "w"); t0 = time.time()
while time.time() - t0 < win:
    try:
        r = c.read_holding_registers(0, count=7).registers
        f.write(f"{time.time()-t0:.3f},{max(r[0],r[6])},{r[1]},{r[4]}\n"); f.flush()
    except Exception:
        pass
    time.sleep(0.1)
f.close()
