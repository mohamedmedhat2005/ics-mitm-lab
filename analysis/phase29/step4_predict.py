#!/usr/bin/env python3
"""STEP 4 per-trial prediction vs measurement (Eq. (2) peak, Eq. (3) warning time).

CALIBRATED predictions (not bounds): tau_d = 1.0 s from the xdot=2 baseline max peak 97.0 cm.
Usage:
  step4_predict.py <cond A|B|C> <xdot cm/s> <ground_csv> <summary_json> <hmiview_csv> <out_json>
Prints a CSV row: cond,xdot,setpoint_meas,xbar_o,peak_meas,peak_pred,peak_err,warn_meas,warn_pred,warn_err,trip,ge100
"""
import sys, json, csv

cond, xdot, gcsv, sjson, hv, outj = sys.argv[1], float(sys.argv[2]), sys.argv[3], sys.argv[4], sys.argv[5], sys.argv[6]
TAU_D = 1.0   # calibrated from the xdot=2 baseline max peak 97.0 cm (point estimate, not a bound)
L_THR = 95.0  # L_max - delta

# measured peak from ground truth
peak_meas = 0.0
try:
    for r in csv.reader(open(gcsv)):
        if len(r) >= 2:
            peak_meas = max(peak_meas, float(r[1]))
except Exception:
    pass

# operator baseline xbar_o: mean operator level in the pre-attack (learn) window
xbar_o = None
try:
    rows = list(csv.DictReader(open(hv)))
    lvlcol = "level" if rows and "level" in rows[0] else None
    tcol = "t_rel" if rows and "t_rel" in rows[0] else None
    if lvlcol and tcol:
        pre = [float(r[lvlcol]) for r in rows if float(r[tcol]) < 8.0]
        if pre:
            xbar_o = sum(pre) / len(pre)
except Exception:
    pass

# measured warning time = trip - first alarm (cross-channel or xgb, whichever first)
trip = warn_meas = None
try:
    s = json.load(open(sjson))
    trip = s.get("interlock_trip_latency_s")
    a = [s.get("xc_detection_latency_s"), s.get("xgb_detection_latency_s")]
    a = [x for x in a if x is not None]
    first = min(a) if a else None
    if trip is not None and first is not None:
        warn_meas = trip - first
except Exception:
    pass

peak_pred = L_THR + xdot * TAU_D
peak_err = abs(peak_meas - peak_pred) if peak_meas else None
warn_pred = ((90.0 - xbar_o) / xdot) if xbar_o is not None else None
warn_err = abs(warn_meas - warn_pred) if (warn_meas is not None and warn_pred is not None) else None
ge100 = 1 if peak_meas >= 100 else 0

res = dict(cond=cond, xdot=xdot, xbar_o=xbar_o, peak_meas=peak_meas, peak_pred=peak_pred,
           peak_err=peak_err, warn_meas=warn_meas, warn_pred=warn_pred, warn_err=warn_err,
           interlock_trip_latency_s=trip, ge100=ge100)
json.dump(res, open(outj, "w"), indent=1)


def s_(x):
    return "NA" if x is None else (f"{x:.3f}" if isinstance(x, float) else str(x))


print(",".join(s_(v) for v in [cond, xdot, xbar_o, peak_meas, peak_pred, peak_err,
                               warn_meas, warn_pred, warn_err, trip, ge100]))
