#!/usr/bin/env python3
"""Write figdata13/n100/CHECKIN_step4.md from the n=100 full-stack + cross-channel results."""
import json, os
import numpy as np
from scipy.stats import beta

OUT = "figdata13/n100"
def cp(k, n, a=0.05):
    lo = 0.0 if k == 0 else beta.ppf(a/2, k, n-k+1)
    hi = 1.0 if k == n else beta.ppf(1-a/2, k+1, n-k)
    return lo, hi

L = ["# CHECK-IN step 4 — 100-trial decisive full-stack campaign\n",
     "Pre-registered n=100 to tighten the Clopper-Pearson CIs vs the n=30 run. Keep ALL negatives.\n"]
try:
    R = json.load(open(os.path.join(OUT, "fullstack_results.json")))
    import pandas as pd
    R = pd.DataFrame(R)
    n = len(R)
    def rate(col):
        v = R[col].dropna().astype(int); return int(v.sum()), int(len(v))
    L.append(f"**n = {n} trials.** Per-layer outcome (k/n, CP 95%):\n")
    for label, col in [("attacker learned+ran", "attacker_learned"),
                       ("ML alarm (K=1)  [EVADED=low]", "ml_alarm_K1"),
                       ("ML alarm (K=2)", "ml_alarm_K2"),
                       ("liveness alarm  [EVADED=low]", "liveness_alarm"),
                       ("interlock watchdog TRIP", "watchdog_trip"),
                       ("watchdog sensor-tamper", "watchdog_tamper"),
                       ("overflow >=95cm", "overflow95"),
                       ("overflow >=100cm (TANK_MAX)", "overflow100"),
                       ("overflow >=120cm", "overflow120")]:
        k, nn = rate(col); lo, hi = cp(k, nn)
        L.append(f"- {label}: {k}/{nn} = {k/nn:.3f}  [{lo:.3f}, {hi:.3f}]")
    peak = R["peak_cm"].values
    L.append(f"\n- ground-truth peak: mean {peak.mean():.1f} cm, max {peak.max():.1f} cm")
    trip = R["trip_time_s"].dropna().values.astype(float)
    if len(trip):
        L.append(f"- interlock trip time: median {np.median(trip):.1f}s, "
                 f"P95 {np.percentile(trip,95):.1f}s, max {trip.max():.1f}s")
    mll = R["ml_latency_K1_s"].dropna().values
    if len(mll):
        L.append(f"- ML detection latency (when alarmed, n={len(mll)}): median {np.median(mll):.1f}s")
except Exception as e:
    L.append(f"(full-stack results not available: {e})")

try:
    IX = json.load(open(os.path.join(OUT, "indep", "indep_results.json")))
    import pandas as pd
    IX = pd.DataFrame(IX)
    k = int(IX["xchan_alarm_K1"].sum()); nn = len(IX); lo, hi = cp(k, nn)
    fp = int(IX["xchan_fp_benignwin"].sum())
    L.append(f"\n**Independent cross-channel detector (same {nn} trials):**")
    L.append(f"- cross-channel detection (K=1): {k}/{nn} = {k/nn:.3f}  [{lo:.3f}, {hi:.3f}]")
    L.append(f"- benign-window false positives: {fp}/{nn}")
    lat = IX["xchan_lat_K1"].dropna().values
    if len(lat):
        L.append(f"- cross-channel latency: median {np.median(lat):.1f}s, max {np.max(lat):.1f}s")
except Exception as e:
    L.append(f"\n(cross-channel results not available: {e})")

L.append("\nsource: figdata13/n100/{fullstack_results.json, indep/indep_results.json, metrics.csv}")
open(os.path.join(OUT, "CHECKIN_step4.md"), "w").write("\n".join(L) + "\n")
print("wrote", os.path.join(OUT, "CHECKIN_step4.md"))
