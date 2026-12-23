#!/usr/bin/env python3
"""STEP 2 pump driver: reproduce trial 52's aliased pump toggle as a controlled signal.

Runs INSIDE the PLC container via loopback (same clock as the PLC and the interlock).
Alternates REG_PUMP at the trial-52 cycle and duty, holding REG_VALVE=0 so the true level
climbs, with a random start phase. It is the SOLE writer of pump/valve for STEP 2 (operator
controller and attacker are off). Stops when REG_SAFETY==1 (an interlock trip) or after DUR.

Usage (inside PLC container):
    python3 /tmp/pump_alias_injector.py <DUR_s> <PERIOD_s> <DUTY_on_fraction> <PHASE_s> <OUT_csv>
Writes OUT_csv: wall_ts, t_rel, pump_written  (one row per write edge).
"""
import sys, time
from pymodbus.client import ModbusTcpClient

DUR = float(sys.argv[1]); PERIOD = float(sys.argv[2]); DUTY = float(sys.argv[3])
PHASE = float(sys.argv[4]); OUT = sys.argv[5]
REG_PUMP, REG_VALVE, REG_SAFETY = 1, 2, 4
ON = PERIOD * DUTY
OFF = PERIOD - ON

c = ModbusTcpClient("127.0.0.1", port=502, timeout=2, retries=0); c.connect()
f = open(OUT, "w"); f.write("wall_ts,t_rel,pump_written\n"); f.flush()
t0 = time.time()


def safety_tripped():
    try:
        r = c.read_holding_registers(REG_SAFETY, count=1)
        return (not r.isError()) and r.registers[0] == 1
    except Exception:
        return False


def write(reg, val):
    try:
        c.write_register(reg, val)
    except Exception:
        pass


def log(pump):
    f.write(f"{time.time():.3f},{time.time()-t0:.3f},{pump}\n"); f.flush()


# Relative-sleep toggle at the trial-52 cadence. The mean cycle is PERIOD (0.5031 s) plus the
# natural per-cycle modbus write/read latency and OS-scheduler jitter -- the same jitter the
# real attacker's 0.5 s force_pump loop had. This jitter is WANTED: a perfectly rigid 0.503 s
# grid phase-locks against the PLC's own 1 Hz physics tick (1.0/0.503 ~= 2:1) and the level
# stops climbing, a confound that is absent in the real run. valve stays 0 so the level holds
# during OFF and climbs during ON. A random PHASE offsets the first edge per trial. Each edge's
# wall-clock time is logged to OUT so the realised cycle/duty is measured, not assumed.
write(REG_VALVE, 0)
if PHASE > 0:                       # start partway into the OFF part of the cycle
    write(REG_PUMP, 0); log(0)
    end = time.time() + min(PHASE, OFF)
    while time.time() < end and not safety_tripped():
        time.sleep(0.005)
while time.time() - t0 < DUR:
    if safety_tripped():
        break
    write(REG_PUMP, 1); write(REG_VALVE, 0); log(1)
    end = time.time() + ON
    while time.time() < end and not safety_tripped():
        time.sleep(0.005)
    if safety_tripped():
        break
    write(REG_PUMP, 0); log(0)       # valve stays 0: level holds, does not drain
    end = time.time() + OFF
    while time.time() < end and not safety_tripped():
        time.sleep(0.005)
f.close()
