"""Replay the interlock's polling against the recorded 10 Hz trace of trial 52.

Run from the repository root:
    python3 analysis/phase29/trial52_alias_replay.py
Ground trace columns: time, level (max of both sensors), pump, safety.
"""
import bisect
import csv
import json
import statistics as st


def ground(path):
    with open(path) as f:
        return [[float(v) for v in row] for row in csv.reader(f) if len(row) >= 4]


def poll_periods():
    out = []
    for arm in "AB":
        for t in range(1, 31):
            with open(f"figdata14/stall_inject/arm_{arm}/trace_{t}.csv") as f:
                v = [(float(r["t_rel"]), int(float(r["ihb"]))) for r in csv.DictReader(f)]
            ch = [b for a, b in zip(v, v[1:]) if a[1] != b[1]]
            if len(ch) > 10:
                out.append((ch[-1][0] - ch[0][0]) / ((ch[-1][1] - ch[0][1]) % 65536))
    return out


def replay(rows, period, need_pump, phases=1000):
    times = [r[0] for r in rows]
    cross = next(r[0] for r in rows if r[1] >= 95 and r[0] > 8)
    delays = []
    for j in range(phases):
        t, hit = cross + period * j / phases, None
        while t <= times[-1]:
            row = rows[max(0, bisect.bisect_right(times, t) - 1)]
            if row[1] >= 95 and (row[2] == 1 or not need_pump):
                hit = t - cross
                break
            t += period
        delays.append(hit)
    return delays


rows = ground("figdata14/n100_hb_perfect/ground_52.csv")
high = [r for r in rows if r[1] >= 95]
rise = [b[0] for a, b in zip(high, high[1:]) if a[2] == 0 and b[2] == 1]
periods = poll_periods()
period = st.median(periods)
res = {
    "poll_period_median_s": period,
    "poll_period_min_max_s": [min(periods), max(periods)],
    "pump_cycle_mean_s": (rise[-1] - rise[0]) / (len(rise) - 1),
    "pump_on_fraction_level_ge_95": sum(r[2] for r in high) / len(high),
    "miss_fraction_by_period": {},
}
for p in (period, 0.500, 0.502, 0.504, 0.506, 0.508, 0.510, 0.515, 0.520):
    d = replay(rows, p, True)
    res["miss_fraction_by_period"][f"{p:.4f}"] = sum(x is None for x in d) / len(d)
d = replay(rows, period, False)
res["level_only"] = {"missed": sum(x is None for x in d), "max_delay_s": max(d)}
print(json.dumps(res, indent=2))
