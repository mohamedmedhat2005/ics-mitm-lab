#!/usr/bin/env python3
"""STEP 2 per-trial metrics. Reads the 10 Hz ground trace and the per-poll interlock log,
writes a per-trial JSON and prints one CSV row.

Usage:
  step2_metrics.py <ground_csv> <ilog_csv> <arm> <trial> <start_level> <phase> <benign 0|1> <out_json>
ground columns (no header): t_rel, level=max(reg0,reg6), pump, safety
ilog columns (header): wall_ts, level, pump, tripped
CSV row: trial,arm,benign,start_level,phase,crossing_t,trip_t,delay,peak,missed,ge100,n_poll,valid,reason
"""
import sys, json, csv

g, il, arm, trial, start, phase, benign, outj = sys.argv[1:9]
benign = int(benign)

rows = []
try:
    with open(g) as f:
        for r in csv.reader(f):
            if len(r) >= 4:
                rows.append((float(r[0]), float(r[1]), int(float(r[2])), int(float(r[3]))))
except Exception:
    rows = []

polls = []
try:
    with open(il) as f:
        rd = csv.DictReader(f)
        for r in rd:
            polls.append((r["wall_ts"], float(r["level"]), int(float(r["pump"])), int(float(r["tripped"]))))
except Exception:
    polls = []

peak = max((r[1] for r in rows), default=0.0)
crossing_t = next((r[0] for r in rows if r[1] >= 95), None)
trip_t = next((r[0] for r in rows if r[3] == 1), None)
delay = (trip_t - crossing_t) if (trip_t is not None and crossing_t is not None) else None
ge100 = 1 if peak >= 100 else 0
# missed: the level crossed 95 but no trip was recorded by end of trace
missed = 1 if (crossing_t is not None and trip_t is None) else 0

# validity (pre-registered V5/V6 + injector/poll sanity). Outcome does NOT affect validity.
reason = "ok"
valid = 1
if not rows:
    valid, reason = 0, "empty_ground"
elif not polls:
    valid, reason = 0, "empty_ilog"
elif benign == 0:
    # V5: the injector must have toggled the pump at least once (both 0 and 1 seen)
    pumps = {r[2] for r in rows}
    if not ({0, 1} <= pumps):
        valid, reason = 0, "pump_did_not_toggle"
    elif crossing_t is None:
        valid, reason = 0, "level_never_reached_95"
else:
    # benign: level should stay below 95 the whole trial (no climb)
    if peak >= 95:
        valid, reason = 0, "benign_reached_95"

res = dict(trial=int(trial), arm=arm, benign=benign, start_level=float(start), phase=float(phase),
           crossing_t=crossing_t, trip_t=trip_t, delay=delay, peak=peak, missed=missed,
           ge100=ge100, false_trip=(1 if (benign and trip_t is not None) else 0),
           n_poll=len(polls), valid=valid, reason=reason)
json.dump(res, open(outj, "w"), indent=1)


def s(x):
    return "NA" if x is None else (f"{x:.3f}" if isinstance(x, float) else str(x))


print(",".join(s(v) for v in [trial, arm, benign, start, phase, crossing_t, trip_t, delay,
                              round(peak, 1), missed, ge100, len(polls), valid, reason]))
