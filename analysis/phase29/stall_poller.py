#!/usr/bin/env python3
"""
Stall-injection poller -- runs INSIDE the ids container (which shares the plc network
namespace, so 127.0.0.1:502 is the PLC's real Modbus server, read unspoofed over loopback,
and shares the ids PID namespace, so it can signal the watchdog process). One process, one
clock: it is the single measurement instrument for the stall-injection experiment.

argv: wd_pid stop_level fallback_s dur_s out_json trace_csv
- Samples regs 0..9 over loopback at ~10 Hz for dur_s seconds (true level = max(reg0,reg6);
  reg4 = safety; reg9 = interlock heartbeat).
- When true level >= stop_level (or elapsed >= fallback_s), SIGSTOPs wd_pid, then verifies the
  stall: /proc/<pid>/status State must be 'T', and reg9 must be unchanged over a 1 s window.
- Keeps sampling to dur_s, then writes the full trace and a JSON summary with the
  pre-registered metrics (stall validity, time-to-safe from stop and from last reg9 change).
Stdlib + pymodbus only (same as watchdog.py; pymodbus 3.6.9 in the ids image).
"""
import sys, os, time, signal, json, csv
from pymodbus.client import ModbusTcpClient

wd_pid = int(sys.argv[1]); stop_level = float(sys.argv[2]); fallback = float(sys.argv[3])
dur = float(sys.argv[4]); out_json = sys.argv[5]; trace_csv = sys.argv[6]

c = ModbusTcpClient("127.0.0.1", port=502, timeout=2, retries=0); c.connect()
t0 = time.time()
rows = []  # (elapsed, level, pump, valve, safety, ihb)
stopped = False
stop_t = stop_level_val = stop_safety = stop_pump = ihb_at_stop = None
wd_state = None
ihb_freeze = None

def read_ihb():
    try:
        return c.read_holding_registers(9, count=1).registers[0]
    except Exception:
        return None

while True:
    el = time.time() - t0
    if el > dur:
        break
    try:
        regs = c.read_holding_registers(0, count=10).registers
    except Exception:
        time.sleep(0.1); continue
    reg0, pump, valve, sp, safety = regs[0], regs[1], regs[2], regs[3], regs[4]
    reg6, ihb = regs[6], regs[9]
    level = max(reg0, reg6)
    rows.append((round(el, 3), level, pump, valve, safety, ihb))

    if not stopped and (level >= stop_level or el >= fallback):
        stop_t = el; stop_level_val = level; stop_safety = safety; stop_pump = pump
        ihb_at_stop = ihb
        # SIGSTOP EVERY watchdog process (defensive: enumerate /proc for wd.py), not only wd_pid
        stopped_pids = []
        for d in os.listdir("/proc"):
            if not d.isdigit():
                continue
            try:
                cmd = open(f"/proc/{d}/cmdline", "rb").read().replace(b"\0", b" ").decode()
            except Exception:
                continue
            if "wd.py" in cmd and "python" in cmd:
                try:
                    os.kill(int(d), signal.SIGSTOP); stopped_pids.append(int(d))
                except Exception as e:
                    wd_state = f"SIGSTOP_ERR:{e}"
        if wd_pid not in stopped_pids:
            try:
                os.kill(wd_pid, signal.SIGSTOP); stopped_pids.append(wd_pid)
            except Exception as e:
                wd_state = f"SIGSTOP_ERR:{e}"
        time.sleep(0.05)
        try:
            st = open(f"/proc/{wd_pid}/status").read()
            wd_state = next(l.split()[1] for l in st.splitlines() if l.startswith("State:"))
        except Exception as e:
            wd_state = wd_state or f"STATUS_ERR:{e}"
        ihb_a = read_ihb(); time.sleep(1.0); ihb_b = read_ihb()
        ihb_freeze = {"ihb_before": ihb_a, "ihb_after_1s": ihb_b,
                      "frozen": (ihb_a is not None and ihb_a == ihb_b)}
        stopped = True
    time.sleep(0.1)

with open(trace_csv, "w", newline="") as f:
    w = csv.writer(f)
    w.writerow(["t_rel", "level", "pump", "valve", "safety", "ihb"])
    for r in rows:
        w.writerow(r)

# time-to-safe: first safety==1 at or after the stop instant
first_safe = None
for (el, level, pump, valve, safety, ihb) in rows:
    if stopped and el >= stop_t and safety == 1:
        first_safe = el; break
# last reg9 change at or before the stop instant (when the heartbeat actually went stale)
last_ihb_change = None
prev = None
for (el, level, pump, valve, safety, ihb) in rows:
    if stop_t is not None and el > stop_t:
        break
    if prev is None or ihb != prev:
        last_ihb_change = el; prev = ihb

peak = max((r[1] for r in rows), default=0)
res = {
    "wd_pid": wd_pid,
    "watchdog_pids_stopped": stopped_pids if stopped else [],
    "n_watchdogs_stopped": len(stopped_pids) if stopped else 0,
    "stopped": stopped,
    "stop_elapsed_s": stop_t,
    "level_at_stop": stop_level_val,
    "safety_at_stop": stop_safety,
    "pump_at_stop": stop_pump,
    "wd_state_after_stop": wd_state,            # 'T' == stopped, valid
    "ihb_freeze_check": ihb_freeze,             # frozen==True confirms the stall
    "ihb_at_stop": ihb_at_stop,
    "last_ihb_change_s": last_ihb_change,
    "first_safe_elapsed_s": first_safe,
    "time_to_safe_from_stop_s": (first_safe - stop_t) if (first_safe is not None and stop_t is not None) else None,
    "time_to_safe_from_last_ihb_change_s": (first_safe - last_ihb_change) if (first_safe is not None and last_ihb_change is not None) else None,
    "peak_level": peak,
    "final_safety": rows[-1][4] if rows else None,
    "n_samples": len(rows),
}
json.dump(res, open(out_json, "w"), indent=2)
print(json.dumps(res))
