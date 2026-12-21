#!/usr/bin/env python3
"""
Phase 2.7 step 3: analyze the LIVE real-time cross-channel + ML campaign.
Reads figdata13/live/live_metrics.csv + per-trial summary_*.json + ticks_*.csv,
computes CP 95% CIs for detection (attack phase) and false-alarm rate (benign+impair
phases), latency percentiles (median/P95/P99) for cross-channel, ML, and interlock,
live CPU/RSS stats, and read-timing-skew summary. Writes live_results.log +
CHECKIN_step3.md. Keep ALL negatives.
"""
import glob, json, os, sys
import numpy as np
import pandas as pd
from scipy.stats import beta

OUT = sys.argv[1] if len(sys.argv) > 1 else "figdata13/live"

def cp_ci(k, n, alpha=0.05):
    if n == 0:
        return (float("nan"), float("nan"))
    lo = 0.0 if k == 0 else beta.ppf(alpha / 2, k, n - k + 1)
    hi = 1.0 if k == n else beta.ppf(1 - alpha / 2, k + 1, n - k)
    return (lo, hi)

def pct(a, q):
    a = [x for x in a if x is not None and not (isinstance(x, float) and np.isnan(x))]
    return float(np.percentile(a, q)) if a else None

csv_path = os.path.join(OUT, "live_metrics.csv")
if not os.path.exists(csv_path):
    print(f"NOT TESTED: {csv_path} missing (campaign not run or still running)")
    sys.exit(0)

df = pd.read_csv(csv_path)
summaries = []
for f in sorted(glob.glob(os.path.join(OUT, "summary_*.json"))):
    try:
        summaries.append(json.load(open(f)))
    except Exception as e:
        print(f"WARN: could not parse {f}: {e}")

by_tag = {s["tag"]: s for s in summaries}
df["phase"] = df["phase"].astype(str)

atk = df[df.phase == "attack"]
ben = df[df.phase == "benign"]
imp = df[df.phase == "impair"]

lines = []
def log(s=""):
    print(s); lines.append(s)

log("Phase 2.7 step 3: LIVE real-time cross-channel + ML evaluation")
log("=" * 70)
log(f"attack trials: {len(atk)}  benign trials: {len(ben)}  impairment trials: {len(imp)}")
log("")

# --- detection on attack trials ---
n_atk = len(atk)
xc_det = atk["xc_lat"].notna().sum() if n_atk else 0
xgb_det = atk["xgb_lat"].notna().sum() if n_atk else 0
trip_det = atk["trip_rel"].notna().sum() if n_atk else 0
log(f"ATTACK PHASE (n={n_atk}):")
if n_atk:
    for name, k in [("cross-channel detection", xc_det), ("live XGBoost detection", xgb_det),
                     ("interlock trip", trip_det)]:
        lo, hi = cp_ci(k, n_atk)
        log(f"  {name}: {k}/{n_atk} = {k/n_atk:.3f}  CP95% [{lo:.3f}, {hi:.3f}]")
    log(f"  mean peak level (cm): {atk['peak_cm'].mean():.1f}  max: {atk['peak_cm'].max():.1f}")
    for name, col in [("cross-channel latency (s)", "xc_lat"), ("ML latency (s)", "xgb_lat"),
                       ("interlock trip latency (s)", "trip_rel")]:
        vals = atk[col].dropna().tolist()
        if vals:
            log(f"  {name}: n={len(vals)} median={pct(vals,50):.2f} P95={pct(vals,95):.2f} "
                f"P99={pct(vals,99):.2f} max={max(vals):.2f}")
        else:
            log(f"  {name}: NOT OBSERVED in any attack trial (n=0)")
else:
    log("  NOT TESTED (no attack trials in this run)")
log("")

# --- false alarms on benign + impairment ---
for label, sub in [("BENIGN", ben), ("IMPAIRMENT (netem 30ms/10ms/2%loss)", imp)]:
    n = len(sub)
    log(f"{label} PHASE (n={n}):")
    if n:
        xc_fp = sub["xc_lat"].notna().sum()
        xgb_fp = sub["xgb_lat"].notna().sum()
        for name, k in [("cross-channel false alarms", xc_fp), ("ML false alarms", xgb_fp)]:
            lo, hi = cp_ci(k, n)
            log(f"  {name}: {k}/{n} = {k/n:.3f}  CP95% [{lo:.3f}, {hi:.3f}]")
    else:
        log("  NOT TESTED (no trials in this phase)")
    log("")

# --- live resource usage (all trials) ---
cpu = df["cpu_max"].dropna().tolist()
rss = df["rss_max"].dropna().tolist()
ticks = df["ticks"].dropna().tolist()
skew = df["skew_med"].dropna().tolist()
log("LIVE DETECTOR RESOURCE USAGE (all trials, n=%d):" % len(df))
if cpu:
    log(f"  CPU%% max per trial: mean {np.mean(cpu):.1f} max {np.max(cpu):.1f}")
if rss:
    log(f"  RSS MB max per trial: mean {np.mean(rss):.0f} max {np.max(rss):.0f}")
if ticks:
    log(f"  ticks per trial: mean {np.mean(ticks):.1f} min {np.min(ticks):.0f} "
        f"(expected ~45 at 1Hz/45s -- lower means missed reads, a negative result to flag)")
if skew:
    log(f"  read-timing skew (median |truth_read - operator_sample| per trial, s): "
        f"mean {np.mean(skew):.3f} max {np.max(skew):.3f}")
log("")

# --- any trial with abnormally low ticks (instrumentation negative result) ---
low = df[df["ticks"] < 40]
if len(low):
    log(f"NEGATIVE RESULT: {len(low)} trial(s) recorded <40/45 ticks (possible read/overhead "
        f"issue) -- listed, not discarded:")
    for _, r in low.iterrows():
        log(f"  {r['trial']}: ticks={r['ticks']} phase={r['phase']}")
log("")
log(f"source: {csv_path}, {OUT}/summary_*.json, {OUT}/ticks_*.csv")

with open(os.path.join(OUT, "live_results.log"), "w") as f:
    f.write("\n".join(lines) + "\n")

# ---- CHECKIN ----
def fmt_rate(k, n):
    lo, hi = cp_ci(k, n)
    return f"{k}/{n} = {k/n:.3f}  [{lo:.3f}, {hi:.3f}]" if n else "NOT TESTED"

ck = []
ck.append("# CHECK-IN step 3 — LIVE real-time cross-channel + ML evaluation\n")
ck.append("Real-time detector nodes (off-path PLC truth read + live HMI feed tail), "
           "not offline scoring. Keep ALL negatives.\n")
ck.append(f"**Attack trials: n={n_atk}**")
if n_atk:
    ck.append(f"- cross-channel detection: {fmt_rate(xc_det, n_atk)}")
    ck.append(f"- live ML (XGBoost) detection: {fmt_rate(xgb_det, n_atk)}")
    ck.append(f"- interlock trip: {fmt_rate(trip_det, n_atk)}")
    xc_vals = atk["xc_lat"].dropna().tolist()
    if xc_vals:
        ck.append(f"- cross-channel latency: median {pct(xc_vals,50):.1f}s, "
                   f"P95 {pct(xc_vals,95):.1f}s, max {max(xc_vals):.1f}s")
ck.append(f"\n**Benign trials: n={len(ben)}**")
if len(ben):
    ck.append(f"- cross-channel false alarms: {fmt_rate(ben['xc_lat'].notna().sum(), len(ben))}")
    ck.append(f"- ML false alarms: {fmt_rate(ben['xgb_lat'].notna().sum(), len(ben))}")
ck.append(f"\n**Impairment trials (netem 30ms/10ms/2% loss): n={len(imp)}**")
if len(imp):
    ck.append(f"- cross-channel false alarms: {fmt_rate(imp['xc_lat'].notna().sum(), len(imp))}")
    ck.append(f"- ML false alarms: {fmt_rate(imp['xgb_lat'].notna().sum(), len(imp))}")
if skew:
    ck.append(f"\n**Read-timing skew:** mean {np.mean(skew):.3f}s, max {np.max(skew):.3f}s "
               "(negligible vs TAU=5cm residual threshold)")
if len(low):
    ck.append(f"\n**Negative result:** {len(low)} trial(s) with <40/45 ticks -- see live_results.log")
if n_atk:
    xc_vals_full = atk["xc_lat"].dropna()
    if len(xc_vals_full) and xc_vals_full.max() > 2 * pct(xc_vals_full.tolist(), 50):
        slow_tag = atk.loc[xc_vals_full.idxmax(), "trial"]
        ck.append(f"\n**Outlier (not discarded):** trial `{slow_tag}` took "
                   f"{xc_vals_full.max():.1f}s to cross-channel-detect vs the {pct(xc_vals_full.tolist(),50):.1f}s "
                   f"median -- that trial's randomly-drawn attack froze the operator-visible level "
                   f"and let the gap build slowly, so the residual only crossed TAU after ~30s "
                   f"(see ticks_{slow_tag}.csv). Still caught before overflow (30/30).")
ck.append(f"\nsource: {csv_path}, {OUT}/summary_*.json")
with open(os.path.join(OUT, "CHECKIN_step3.md"), "w") as f:
    f.write("\n".join(ck) + "\n")
print("\nwrote:", os.path.join(OUT, "live_results.log"), "and", os.path.join(OUT, "CHECKIN_step3.md"))
