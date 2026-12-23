#!/usr/bin/env python3
"""
Window-based stall-injection poller for the FIXED STEP 3 (no timed fallback).

Runs INSIDE the ids container (shares the plc network + PID namespaces), so 127.0.0.1:502 is the
PLC's real Modbus server read unspoofed over loopback, and it can SIGSTOP the watchdog process.
One process, one clock: the single measurement instrument.

argv: wd_pid stop_lo stop_hi onset_s postobs_s out_json trace_csv
- Samples regs 0..9 at ~10 Hz (true level = max(reg0,reg6); reg4=safety; reg9=interlock heartbeat).
- Stops the interlock ONLY when, AFTER attack onset (el >= onset_s), the level is first read inside
  [stop_lo, stop_hi] cm WITH pump == 1. There is NO timed fallback: if that window is not hit
  within STALL_DEADLINE_S seconds the trial is left UNSTALLED (stopped=False -> invalid upstream).
- After a stall it keeps sampling postobs_s more seconds to capture the peak and time-to-safe,
  then stops. On SIGSTOP it verifies /proc/<pid>/status State=='T' and that reg9 is frozen over 1 s.
Stdlib + pymodbus only (pymodbus 3.6.9 in the ids image).
"""
import sys, os, time, signal, json, csv
from pymodbus.client import ModbusTcpClient

wd_pid = int(sys.argv[1]); stop_lo = float(sys.argv[2]); stop_hi = float(sys.argv[3])
onset = float(sys.argv[4]); postobs = float(sys.argv[5]); out_json = sys.argv[6]; trace_csv = sys.argv[7]
STALL_DEADLINE_S = 60.0   # if the pump-on 88-90 window is not hit within 60 s of start -> invalid
HARD_CAP_S = STALL_DEADLINE_S + postobs + 5.0

c = ModbusTcpClient("127.0.0.1", port=502, timeout=2, retries=0); c.connect()
t0 = time.time()
rows = []
stopped = False
stop_t = stop_level_val = stop_safety = stop_pump = ihb_at_stop = None
wd_state = None
ihb_freeze = None
stopped_pids = []
no_stall_reason = None


def read_ihb():
    try:
        return c.read_holding_registers(9, count=1).registers[0]
    except Exception:
        return None


while True:
    el = time.time() - t0
    if stopped and el >= stop_t + postobs:
        break
    if not stopped and el >= STALL_DEADLINE_S:
        no_stall_reason = f"no pump-on {stop_lo:.0f}-{stop_hi:.0f} window within {STALL_DEADLINE_S:.0f}s"
        break
    if el > HARD_CAP_S:
        break
    try:
        regs = c.read_holding_registers(0, count=10).registers
    except Exception:
        time.sleep(0.1); continue
    reg0, pump, valve, sp, safety = regs[0], regs[1], regs[2], regs[3], regs[4]
    reg6, ihb = regs[6], regs[9]
    level = max(reg0, reg6)
    rows.append((round(el, 3), level, pump, valve, safety, ihb))

    # stop ONLY on the pump-on, in-window condition after attack onset -- no timed fallback
    if not stopped and el >= onset and pump == 1 and stop_lo <= level <= stop_hi:
        stop_t = el; stop_level_val = level; stop_safety = safety; stop_pump = pump; ihb_at_stop = ihb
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

first_safe = None
for (el, level, pump, valve, safety, ihb) in rows:
    if stopped and el >= stop_t and safety == 1:
        first_safe = el; break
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
    "stop_window": [stop_lo, stop_hi],
    "onset_s": onset,
    "watchdog_pids_stopped": stopped_pids,
    "n_watchdogs_stopped": len(stopped_pids),
    "stopped": stopped,
    "no_stall_reason": no_stall_reason,
    "stop_elapsed_s": stop_t,
    "level_at_stop": stop_level_val,
    "safety_at_stop": stop_safety,
    "pump_at_stop": stop_pump,
    "wd_state_after_stop": wd_state,
    "ihb_freeze_check": ihb_freeze,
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
