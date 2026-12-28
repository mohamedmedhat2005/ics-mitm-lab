#!/usr/bin/env python3
"""
Phase 2.9 Experiment 14: LIVE combined-defense monitor under x_r (off-path channel) compromise.

One process = one trial. Runs on the HOST. Each tick (~1 Hz):
  * reads the PLC OFF-PATH over the bridge (reg0..reg6); truth x_r = max(reg0, reg6), identical
    to analysis/phase2/samp_interlock.py's logged g_level and to the offline perturb() input in
    analysis/phase29/compromised_channel.py. (Trustworthiness of this bridge read is validated
    against the in-netns ground sampler in the STEP-1 smoke check.)
  * applies a FAULT to x_r ONLY (software, post-read): bias / delay / drift / freeze. The PLC
    registers, the operator view, and the pump/valve write path are never touched -- the causal
    online equivalent of compromised_channel.perturb(g_level).
  * reads the OPERATOR view x_o live (docker exec <hmi> tail -n1 /tmp/hmiview.csv).
  * MODE:
      combined   -> trip if (cross-channel alarm) OR (stuck-sensor alarm)
      limit-only -> trip if x_r_eff >= SAFETY_LIMIT (= TANK_MAX_CM - SENSOR_MARGIN); the
                    cross-channel and stuck-sensor rules are DISABLED (reproduces the
                    "interlock-alone" column live).
  * forces the latch exactly once by writing REG_SAFETY=1 via a LOOPBACK write inside the ids
    container (docker exec <ids> ... 127.0.0.1:502), which the HMI<->PLC ARP-MITM cannot
    intercept. The stock defense/watchdog.py is NOT run in these arms (its code is unchanged);
    this monitor is the SOLE live latch-forcing defense.

Fixed detector params (unchanged from prior work; NOT a tuning target here):
  tau = 5 cm, K = 1 (cross-channel debounce), N = 3 (stuck-sensor consecutive non-increasing
  ticks while pump==1). Values from indep_channel_detect.py / stuck_sensor_check.py.

--latch on  : force REG_SAFETY=1 when the mode's trip condition first fires (default).
--latch off : observe/log only, never write the latch (used for smoke validation / dry logging).

Writes a per-tick CSV and a summary JSON. Master clock = monitor wall time; onset = --learn.
"""
import os, sys, json, time, argparse, subprocess, collections

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
from pymodbus.client import ModbusTcpClient
from shared.config import REG_SAFETY, TANK_MAX_CM, SENSOR_MARGIN

SAFETY_LIMIT = TANK_MAX_CM - SENSOR_MARGIN   # 95, same constant as defense/watchdog.py

ap = argparse.ArgumentParser()
ap.add_argument("--plc", default="172.20.0.10")
ap.add_argument("--plc-port", type=int, default=502)
ap.add_argument("--ids-container", default="ics-mitm-lab-ids-1")
ap.add_argument("--hmi-container", default="ics-mitm-lab-hmi-1")
ap.add_argument("--hmiview", default="/tmp/hmiview.csv")
ap.add_argument("--duration", type=float, default=45.0)
ap.add_argument("--learn", type=float, default=8.0)
ap.add_argument("--tau", type=float, default=5.0)
ap.add_argument("--kdeb", type=int, default=1)       # cross-channel debounce K
ap.add_argument("--nstuck", type=int, default=3)     # stuck-sensor consecutive ticks N
ap.add_argument("--rate", type=float, default=1.0)
ap.add_argument("--mode", choices=["combined", "limit-only"], required=True)
ap.add_argument("--latch", choices=["on", "off"], default="on")
ap.add_argument("--fault", choices=["none", "bias", "delay", "drift", "freeze"], default="none")
ap.add_argument("--fault-param", type=float, default=0.0,
                help="bias: cm (e.g. -5); delay: seconds (e.g. 2); drift: cm/s (e.g. 0.5); "
                     "freeze: ignored")
ap.add_argument("--tag", required=True)
ap.add_argument("--out", required=True)
args = ap.parse_args()

os.makedirs(args.out, exist_ok=True)
tickf = open(os.path.join(args.out, f"ticks_{args.tag}.csv"), "w")
tickf.write("epoch,t_rel,truth_raw,x_r_eff,x_o,pump,reg4_safety,residual,"
            "cc_alarm,stuck_alarm,latch_forced,trip_source\n")


def op_latest():
    """Operator view (forged, HMI<->PLC path). Columns: ts_epoch, iso, session, t_rel, level,
    pump, valve, setpoint, latch, heartbeat, redundant, label (collector.py COLUMNS)."""
    try:
        out = subprocess.run(["docker", "exec", args.hmi_container, "tail", "-n", "1", args.hmiview],
                             capture_output=True, text=True, timeout=4).stdout.strip()
        if not out or out.startswith("ts_epoch"):
            return None
        p = out.split(",")
        return {"ts": float(p[0]), "t_rel": float(p[3]), "level": float(p[4]), "pump": float(p[5])}
    except Exception:
        return None


def force_latch():
    """Loopback write of REG_SAFETY=1 inside the ids/PLC netns -> cannot be ARP-intercepted."""
    code = ("from pymodbus.client import ModbusTcpClient as M;"
            "c=M('127.0.0.1',port=502,timeout=2);c.connect();"
            f"c.write_register({REG_SAFETY},1);c.close()")
    subprocess.run(["docker", "exec", args.ids_container, "python3", "-c", code],
                   capture_output=True, text=True, timeout=6)


def apply_fault(truth_raw, t_rel, hist, onset_val):
    """Causal/online x_r fault; matches compromised_channel.perturb semantics."""
    f, p = args.fault, args.fault_param
    if f == "none":
        return float(truth_raw)
    if f == "bias":
        return float(truth_raw) + p                       # whole-trial, matches offline bias
    if f == "delay":
        d = int(round(p))                                 # 1 Hz grid: d seconds = d samples
        if d <= 0:
            return float(truth_raw)
        return float(hist[-1 - d]) if len(hist) > d else float(hist[0])
    if f == "freeze":
        return float(onset_val) if (onset_val is not None and t_rel >= args.learn) else float(truth_raw)
    if f == "drift":
        if onset_val is not None and t_rel >= args.learn:
            return float(onset_val) + p * (t_rel - args.learn)
        return float(truth_raw)
    return float(truth_raw)


cli = ModbusTcpClient(args.plc, port=args.plc_port, timeout=2); cli.connect()
hist = collections.deque(maxlen=64)      # raw truth readings (newest last), for the delay fault
prev_xreff = None
cc_run = 0
stuck_run = 0
onset_val = None
latched = False
first_cc = first_stuck = latch_rel = None
trip_source = "none"
ticks = 0

t0 = time.time()
period = 1.0 / args.rate
while time.time() - t0 < args.duration:
    tick_start = time.time()
    t_rel = tick_start - t0
    try:
        rr = cli.read_holding_registers(0, count=7)
        if rr.isError() or len(rr.registers) < 7:
            if not cli.connected:
                cli.connect()
            time.sleep(max(0.0, period - (time.time() - tick_start))); continue
        r = rr.registers
    except Exception:
        try:
            cli.connect()
        except Exception:
            pass
        time.sleep(max(0.0, period - (time.time() - tick_start))); continue

    reg0, reg1, reg4, reg6 = r[0], r[1], r[4], r[6]
    truth_raw = max(reg0, reg6)
    pump_truth = reg1
    hist.append(truth_raw)
    if onset_val is None and t_rel >= args.learn:
        onset_val = truth_raw
    x_r_eff = apply_fault(truth_raw, t_rel, hist, onset_val)

    op = op_latest()
    x_o = op["level"] if op else None
    residual = (x_r_eff - x_o) if x_o is not None else None

    cc_alarm = 0
    stuck_alarm = 0
    if args.mode == "combined":
        if residual is not None:
            cc_run = cc_run + 1 if residual > args.tau else 0
            cc_alarm = int(cc_run >= args.kdeb)
        if prev_xreff is not None and pump_truth == 1 and x_r_eff <= prev_xreff:
            stuck_run += 1
        else:
            stuck_run = 0
        stuck_alarm = int(stuck_run >= args.nstuck)
        trip_now = bool(cc_alarm or stuck_alarm)
    else:  # limit-only
        trip_now = bool(x_r_eff >= SAFETY_LIMIT)

    prev_xreff = x_r_eff

    if t_rel >= args.learn:
        if cc_alarm and first_cc is None:
            first_cc = t_rel
        if stuck_alarm and first_stuck is None:
            first_stuck = t_rel

    latch_forced = 0
    tick_trip_source = ""
    if trip_now and not latched:
        if args.mode == "combined":
            trip_source = "both" if (cc_alarm and stuck_alarm) else ("cc" if cc_alarm else "stuck")
        else:
            trip_source = "limit"
        tick_trip_source = trip_source
        latched = True
        latch_rel = t_rel
    # Latching ESD: once tripped, MAINTAIN REG_SAFETY=1 every tick. The PLC auto-releases the
    # safety latch at SAFE_RELEASE_CM and the attacker re-forces the pump, so a one-shot write
    # does NOT contain; re-asserting every tick holds the plant safe. This matches the offline
    # virtual-interlock model, which treats the trip as terminal (drain then stay safe), and the
    # stock watchdog.py, which re-trips continuously in its own 0.5 s loop.
    if latched and args.latch == "on":
        force_latch()
        latch_forced = 1

    xo_s = "" if x_o is None else f"{x_o:.1f}"
    res_s = "" if residual is None else f"{residual:.1f}"
    tickf.write(f"{tick_start:.3f},{t_rel:.3f},{truth_raw},{x_r_eff:.2f},{xo_s},{reg1},{reg4},"
                f"{res_s},{cc_alarm},{stuck_alarm},{latch_forced},{tick_trip_source}\n")
    tickf.flush()
    ticks += 1
    time.sleep(max(0.0, period - (time.time() - tick_start)))

cli.close(); tickf.close()
summary = {
    "tag": args.tag, "mode": args.mode, "latch": args.latch,
    "fault": args.fault, "fault_param": args.fault_param,
    "tau": args.tau, "kdeb": args.kdeb, "nstuck": args.nstuck,
    "learn": args.learn, "duration": args.duration, "onset_val": onset_val,
    "cc_first_alarm_rel": first_cc,
    "cc_latency_s": (None if first_cc is None else first_cc - args.learn),
    "stuck_first_alarm_rel": first_stuck,
    "stuck_latency_s": (None if first_stuck is None else first_stuck - args.learn),
    "latched": int(latched), "latch_rel": latch_rel,
    "latch_latency_s": (None if latch_rel is None else latch_rel - args.learn),
    "trip_source": trip_source, "ticks": ticks,
}
json.dump(summary, open(os.path.join(args.out, f"summary_{args.tag}.json"), "w"), indent=2)
print(f"[exp14 {args.tag}] mode={args.mode} fault={args.fault}({args.fault_param}) "
      f"cc_lat={summary['cc_latency_s']} stuck_lat={summary['stuck_latency_s']} "
      f"latch={summary['latch_latency_s']} src={trip_source} ticks={ticks}")
