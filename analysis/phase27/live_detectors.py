#!/usr/bin/env python3
"""
Phase 2.7 step 3: LIVE real-time detector node (NOT offline scoring).
Runs for one trial. Every tick (~1 Hz) it:
  * reads the PLC OFF-PATH directly (reg0..reg9 = truth; the attacker's ARP-MITM poisons only the
    HMI<->PLC path, so this host monitor -- standing in for the independent ids node -- sees real
    values). truth_level = max(reg0, reg6), same as the interlock/ground sampler.
  * pulls the OPERATOR's latest believed sample live from the HMI collector feed
    (docker exec <hmi> tail -n1 /tmp/hmiview.csv) -- the forged view a deployed IDS would see.
  * CROSS-CHANNEL detector: residual = truth_level - operator_level; alarm if residual > TAU.
  * LIVE XGBoost detector: online-engineers the 13 features from the OPERATOR stream (exactly like
    train engineer(): first-tick dlevel=0, hb_inc=1) and scores the deployed XGBoost @5% FP.
  * records the interlock trip (reg4->1) on the same clock, the read-timing skew between the two
    channels, and this process's CPU/RAM.
Writes per-tick CSV + a summary JSON. Master time axis = operator t_rel (deployed-IDS clock),
attack onset at t_rel >= LEARN. Run with the xgboost venv python.
"""
import os, sys, json, time, argparse, subprocess, importlib.util
import numpy as np, pandas as pd, psutil
from pymodbus.client import ModbusTcpClient

ap = argparse.ArgumentParser()
ap.add_argument("--plc", default="172.20.0.10")
ap.add_argument("--hmi-container", default="ics-mitm-lab-hmi-1")
ap.add_argument("--hmiview", default="/tmp/hmiview.csv")
ap.add_argument("--hmiview-file", default=None,
                help="Local path to the bind-mounted shared hmiview.csv. When set, the operator "
                     "view is read directly from this file instead of `docker exec <hmi> tail`. "
                     "Used by the full-stack run, where this detector is a container inside the "
                     "PLC netns and cannot docker-exec the HMI. Input plumbing only -- the "
                     "detection logic (tau, K, residual, features, threshold) is unchanged.")
ap.add_argument("--duration", type=float, default=45.0)
ap.add_argument("--learn", type=float, default=8.0)
ap.add_argument("--tau", type=float, default=5.0)
ap.add_argument("--rate", type=float, default=1.0)
ap.add_argument("--tag", required=True)
ap.add_argument("--out", default="figdata13/live")
args = ap.parse_args()

_here = "analysis/phase27"
def _load(mod, fn):
    s = importlib.util.spec_from_file_location(mod, os.path.join(_here, fn))
    m = importlib.util.module_from_spec(s); s.loader.exec_module(m); return m
el = _load("el", "eval_light.py"); e2 = _load("e2", "eval_light2.py")
FEAT = el.FEAT_FULL
DEPLOY = {"n_estimators": 300, "max_depth": 2, "learning_rate": 0.1, "subsample": 0.8,
          "colsample_bytree": 0.8, "min_child_weight": 1, "reg_lambda": 1.0}

# ---- build the deployed XGBoost once (deterministic, same protocol as models2) ----
train = el.load_split("figdata12/train")
core_m, val_m, _ = el.stratified_core_val(train, FEAT)
Xc, yc = train[FEAT].values[core_m], train["label"].values[core_m]
Xv, yv = train[FEAT].values[val_m], train["label"].values[val_m]
cal, kind, _ = e2.calibrate("XGBoost", DEPLOY, Xc, yc, Xv, yv)
THR = e2.threshold_at_fp(cal.proba(Xv)[yv == 0], 0.05)

os.makedirs(args.out, exist_ok=True)
tickf = open(os.path.join(args.out, f"ticks_{args.tag}.csv"), "w")
tickf.write("epoch,op_t_rel,skew_s,truth_max,reg0,reg6,reg1_pump,reg4_safety,op_level,op_pump,"
            "op_hb,op_redundant,residual,proba_xgb,alarm_xc,alarm_xgb\n")

def _last_line_from_file(path):
    """Return the last non-empty line of a local (bind-mounted) file, or ''."""
    last = ""
    try:
        with open(path, "r") as fh:
            for ln in fh:
                ln = ln.strip()
                if ln:
                    last = ln
    except Exception:
        return ""
    return last

def op_latest():
    """Return the operator's latest sample dict, or None.

    Operator-view SOURCE only (input plumbing). The parsing and the values returned are
    identical to the original; the detection logic that consumes this dict is unchanged.
      * --hmiview-file set -> read the last line of the bind-mounted shared hmiview.csv
        directly (full-stack run: the detector is a container in the PLC netns and cannot
        docker-exec the HMI).
      * otherwise           -> original `docker exec <hmi> tail -n1` behaviour (back-compat).
    """
    try:
        if args.hmiview_file:
            out = _last_line_from_file(args.hmiview_file)
        else:
            out = subprocess.run(["docker", "exec", args.hmi_container, "tail", "-n", "1", args.hmiview],
                                 capture_output=True, text=True, timeout=4).stdout.strip()
        if not out or out.startswith("ts_epoch"):
            return None
        p = out.split(",")
        return {"ts": float(p[0]), "t_rel": float(p[3]), "level": float(p[4]), "pump": float(p[5]),
                "valve": float(p[6]), "setpoint": float(p[7]), "latch": float(p[8]),
                "heartbeat": float(p[9]), "redundant": float(p[10])}
    except Exception:
        return None

cli = ModbusTcpClient(args.plc, port=502, timeout=2); cli.connect()
proc = psutil.Process(os.getpid()); proc.cpu_percent(None)
prev_op = None
first_xc = first_xgb = trip_rel = None
cpu_samples, rss_samples = [], []
t0 = time.time()
period = 1.0 / args.rate

while time.time() - t0 < args.duration:
    tick_start = time.time()
    # --- independent off-path read (truth), robust ---
    t_ind = time.time()
    try:
        rr = cli.read_holding_registers(0, count=7)
        if rr.isError() or len(rr.registers) < 7:
            if not cli.connected:
                cli.connect()
            time.sleep(max(0.0, period - (time.time() - tick_start))); continue
        r = rr.registers
    except Exception:
        try: cli.connect()
        except Exception: pass
        time.sleep(max(0.0, period - (time.time() - tick_start))); continue
    reg0, reg1, reg2, reg3, reg4, reg5, reg6 = r[0], r[1], r[2], r[3], r[4], r[5], r[6]
    truth_max = max(reg0, reg6)
    # --- operator view (live) ---
    op = op_latest()
    if op is None:
        time.sleep(max(0.0, period - (time.time() - tick_start))); continue
    skew = t_ind - op["ts"]                       # read-timing skew between channels (s)
    op_rel = op["t_rel"]

    # --- cross-channel detector ---
    residual = truth_max - op["level"]
    a_xc = int(residual > args.tau)

    # --- live XGBoost on operator stream (online engineer, matches train) ---
    if prev_op is None:
        dlevel, hb_inc = 0.0, 1.0
    else:
        dlevel = op["level"] - prev_op["level"]
        hb_inc = op["heartbeat"] - prev_op["heartbeat"]
    resid = op["level"] - op["redundant"]
    feat = {"level": op["level"], "pump": op["pump"], "valve": op["valve"],
            "setpoint": op["setpoint"], "latch": op["latch"], "heartbeat": op["heartbeat"],
            "redundant": op["redundant"], "dlevel": dlevel, "hb_inc": hb_inc, "resid": resid,
            "abs_resid": abs(resid), "phys_viol": int((op["pump"] == 1) and (dlevel <= 0.0)),
            "hb_frozen": int(hb_inc <= 0)}
    x = np.array([[feat[c] for c in FEAT]], dtype=float)
    proba = float(cal.proba(x)[0])
    a_xgb = int(proba >= THR)
    prev_op = op

    # --- record first alarms (only in attack window) and interlock trip ---
    if op_rel >= args.learn:
        if a_xc and first_xc is None: first_xc = op_rel
        if a_xgb and first_xgb is None: first_xgb = op_rel
    if reg4 == 1 and trip_rel is None:
        trip_rel = op_rel

    cpu_samples.append(proc.cpu_percent(None))
    rss_samples.append(proc.memory_info().rss / 1e6)
    tickf.write(f"{t_ind:.3f},{op_rel:.3f},{skew:.3f},{truth_max},{reg0},{reg6},{reg1},{reg4},"
                f"{op['level']:.1f},{op['pump']:.0f},{op['heartbeat']:.0f},{op['redundant']:.1f},"
                f"{residual:.1f},{proba:.4f},{a_xc},{a_xgb}\n")
    tickf.flush()
    time.sleep(max(0.0, period - (time.time() - tick_start)))

cli.close(); tickf.close()
summary = {
    "tag": args.tag, "tau": args.tau, "xgb_threshold": round(THR, 4), "calibration": kind,
    "xc_first_alarm_rel": first_xc, "xc_detection_latency_s": (None if first_xc is None else first_xc - args.learn),
    "xgb_first_alarm_rel": first_xgb, "xgb_detection_latency_s": (None if first_xgb is None else first_xgb - args.learn),
    "interlock_trip_rel": trip_rel, "interlock_trip_latency_s": (None if trip_rel is None else trip_rel - args.learn),
    "cpu_pct_mean": float(np.mean(cpu_samples)) if cpu_samples else None,
    "cpu_pct_max": float(np.max(cpu_samples)) if cpu_samples else None,
    "rss_mb_mean": float(np.mean(rss_samples)) if rss_samples else None,
    "rss_mb_max": float(np.max(rss_samples)) if rss_samples else None,
    "ticks": len(rss_samples),
}
json.dump(summary, open(os.path.join(args.out, f"summary_{args.tag}.json"), "w"), indent=2)
print(f"[live {args.tag}] xc_lat={summary['xc_detection_latency_s']} "
      f"xgb_lat={summary['xgb_detection_latency_s']} trip={summary['interlock_trip_latency_s']} "
      f"cpu_max={summary['cpu_pct_max']} rss_max={summary['rss_mb_max']:.0f}MB ticks={summary['ticks']}")
