#!/usr/bin/env python3
"""Recompute Fig. 2 tank metrics from figdata2 PLC/operator logs (t=0 at first logged sample)."""
import re, csv, sys, datetime as D
OUT = "figdata11/tank_recompute"

def load(path, pat):
    rows = []
    for line in open(path):
        m = re.match(r"(\S+)\s.*?" + pat, line)
        if m:
            rows.append((D.datetime.fromisoformat(m.group(1)), m.groups()[1:]))
    t0 = rows[0][0]
    return [((t - t0).total_seconds(), g) for t, g in rows]

res = {}
tank = load("figdata2/tank_nowd.txt", r"level=(\d+)cm safety=(\d) hb=(\d+)")
T = [t for t, _ in tank]; L = [int(g[0]) for _, g in tank]
i_min = max(i for i in range(len(L)) if L[i] == min(L[:len(L)//2]))      # last sample at the pre-attack minimum
res["rise_start_s (last sample at minimum before rise)"] = T[i_min]
res["level_at_rise_start_cm"] = L[i_min]
i100 = next(i for i in range(len(L)) if L[i] >= 100); res["t_cross_100cm_s"] = T[i100]
i120 = next(i for i in range(len(L)) if L[i] >= 120); res["t_clamp_120cm_s"] = T[i120]
res["rise_rate_cm_per_s (100-min)/(t100-trise)"] = (L[i100] - L[i_min]) / (T[i100] - T[i_min])
# spill proxy: integral of max(0, L-100) dt from 100 cm crossing to clamp
trap = sum(((max(0,L[i]-100)+max(0,L[i+1]-100))/2)*(T[i+1]-T[i]) for i in range(i100, i120))
left = sum(max(0,L[i]-100)*(T[i+1]-T[i]) for i in range(i100, i120))
res["spill_proxy_trapezoid_cm_s (100cm..clamp)"] = trap
res["spill_proxy_left_riemann_cm_s (100cm..clamp)"] = left
op = load("figdata2/operator_nowd.txt", r"level=(\d+) hb=(\d+) alarmed=(\w+)")
frozen = [int(g[0]) for t, g in op if g[2] == "True"]
res["hmi_level_while_alarmed_cm (unique)"] = sorted(set(frozen))
res["hmi_first_alarm_s"] = next(t for t, g in op if g[2] == "True")
wd = load("figdata2/tank_wd.txt", r"level=(\d+)cm safety=(\d) hb=(\d+)")
iw = next(i for i, (t, g) in enumerate(wd) if g[1] == "1")
res["defended_trip_time_s"] = wd[iw][0]; res["defended_trip_level_cm"] = int(wd[iw][1][0])
res["defended_peak_cm"] = max(int(g[0]) for _, g in wd)

with open(f"{OUT}/tank_metrics.txt", "w") as f:
    for k, v in res.items():
        line = f"{k}: {v if not isinstance(v,float) else round(v,3)}"
        print(line); f.write(line + "\n")
with open(f"{OUT}/tank_nowd_series.csv", "w", newline="") as f:
    w = csv.writer(f); w.writerow(["t_s", "level_cm", "safety", "hb"])
    for t, g in tank: w.writerow([round(t,3), *g])
