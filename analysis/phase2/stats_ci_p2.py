#!/usr/bin/env python3
"""
Phase 2 confidence intervals, all derived from raw per-trial logs under figdata11/.
- Clopper-Pearson exact 95% binomial CIs for every k/n proportion.
- Student-t 95% CIs for every mean.
Never type a number by hand: everything here is parsed from the raw files.

Inputs (raw):
  figdata11/p24_interlock/<mode>_<trial>.csv      cols: t,level,pump,safety
  figdata11/p25_integrated/integrated.csv         per-trial summary (script-produced)
  figdata11/failopen_n30/summary.csv              per-trial summary (script-produced)
  figdata11/p26_newrec/heldout_perrec.csv         per-recording ML results (script-produced)

Outputs:
  analysis/phase2/ci_p2_proportions.csv
  analysis/phase2/ci_p2_means.csv
"""
import csv, glob, os, math
from collections import defaultdict
from scipy.stats import beta, t

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
FIG = os.path.join(ROOT, "figdata11")
OUT = os.path.dirname(os.path.abspath(__file__))


def cp(k, n, alpha=0.05):
    """Clopper-Pearson exact two-sided CI."""
    if n == 0:
        return (float("nan"), float("nan"))
    lo = 0.0 if k == 0 else beta.ppf(alpha / 2, k, n - k + 1)
    hi = 1.0 if k == n else beta.ppf(1 - alpha / 2, k + 1, n - k)
    return (lo, hi)


def tci(xs, alpha=0.05):
    n = len(xs)
    if n == 0:
        return (float("nan"),) * 4
    m = sum(xs) / n
    if n == 1:
        return (m, 0.0, float("nan"), float("nan"))
    sd = math.sqrt(sum((x - m) ** 2 for x in xs) / (n - 1))
    h = t.ppf(1 - alpha / 2, n - 1) * sd / math.sqrt(n)
    return (m, sd, m - h, m + h)


props = []  # (label, k, n, lo, hi)
means = []  # (label, n, mean, sd, lo, hi, unit)


# ---- 2.4 interlock: per mode, trip rate k/n and peak level mean ----
modes = defaultdict(list)  # mode -> list of (peak, tripped)
import re
for f in sorted(glob.glob(os.path.join(FIG, "p24_interlock", "*.csv"))):
    base = os.path.basename(f)[:-4]
    if not re.match(r"^(baseline|linkloss|kill|delay5s|sensorbias)_\d+$", base):
        continue  # skip aggregate summaries like interlock_modes.csv
    mode = base.rsplit("_", 1)[0]
    peak = 0
    tripped = 0
    with open(f) as fh:
        for row in csv.reader(fh):
            if len(row) < 4:
                continue
            try:
                lvl = int(row[1]); saf = int(row[3])
            except ValueError:
                continue  # header or malformed line
            peak = max(peak, lvl)
            if saf == 1:
                tripped = 1
    modes[mode].append((peak, tripped))

for mode in sorted(modes):
    trials = modes[mode]
    n = len(trials)
    k = sum(tr for _, tr in trials)
    lo, hi = cp(k, n)
    props.append((f"p24_interlock/{mode}/trip", k, n, lo, hi))
    peaks = [p for p, _ in trials]
    m, sd, mlo, mhi = tci(peaks)
    means.append((f"p24_interlock/{mode}/peak", n, m, sd, mlo, mhi, "cm"))
    kof = sum(1 for p, _ in trials if p >= 120)
    lo2, hi2 = cp(kof, n)
    props.append((f"p24_interlock/{mode}/overflow120", kof, n, lo2, hi2))


# ---- 2.5 integrated: detection & overflow per (netem,mode) + peak mean ----
grp = defaultdict(list)  # (netem,mode) -> rows
with open(os.path.join(FIG, "p25_integrated", "integrated.csv")) as fh:
    for r in csv.DictReader(fh):
        grp[(r["netem"], r["mode"])].append(r)
for (netem, mode) in sorted(grp):
    rows = grp[(netem, mode)]
    n = len(rows)
    kdet = sum(1 for r in rows if int(r["liveness_alarms"]) > 0)
    lo, hi = cp(kdet, n)
    props.append((f"p25/{netem}_{mode}/liveness_detect", kdet, n, lo, hi))
    ktrip = sum(1 for r in rows if int(r["watchdog_trips"]) > 0)
    lo, hi = cp(ktrip, n)
    props.append((f"p25/{netem}_{mode}/watchdog_trip", ktrip, n, lo, hi))
    kof = sum(1 for r in rows if int(r["peak_cm"]) >= 120)
    lo, hi = cp(kof, n)
    props.append((f"p25/{netem}_{mode}/overflow120", kof, n, lo, hi))
    peaks = [int(r["peak_cm"]) for r in rows]
    m, sd, mlo, mhi = tci(peaks)
    means.append((f"p25/{netem}_{mode}/peak", n, m, sd, mlo, mhi, "cm"))


# ---- fail-open before/after: alarm-in-outage rate + first-alarm mean ----
f0a = f1a = f0n = f1n = 0
firsts = []
with open(os.path.join(FIG, "failopen_n30", "summary.csv")) as fh:
    for r in csv.DictReader(fh):
        alarmed = 1 if int(r["alarms"]) > 0 else 0
        if r["file"].startswith("fix0"):
            f0n += 1; f0a += alarmed
        elif r["file"].startswith("fix1"):
            f1n += 1; f1a += alarmed
            if r["first_alarm_s"]:
                firsts.append(float(r["first_alarm_s"]))
lo, hi = cp(f0a, f0n)
props.append(("failopen/original_failopen/alarm_in_outage", f0a, f0n, lo, hi))
lo, hi = cp(f1a, f1n)
props.append(("failopen/fix_failclosed/alarm_in_outage", f1a, f1n, lo, hi))
m, sd, mlo, mhi = tci(firsts)
means.append(("failopen/fix_failclosed/first_alarm_s", len(firsts), m, sd, mlo, mhi, "s"))


# ---- 2.6 held-out ML: pooled recall & false-positive rate per model ----
mdl = defaultdict(lambda: [0, 0, 0, 0])  # model -> [tp, attack_total, fp, normal_total]
with open(os.path.join(FIG, "p26_newrec", "heldout_perrec.csv")) as fh:
    for r in csv.DictReader(fh):
        na = int(r["n_attack"]); nn = int(r["n_normal"])
        fp = int(r["false_pos"])
        rec = r["attack_recall"]
        d = mdl[r["model"]]
        d[1] += na
        if rec != "na":
            d[0] += round(float(rec) * na)
        d[2] += fp
        d[3] += nn
for model, (tp, at, fp, nn) in sorted(mdl.items()):
    lo, hi = cp(tp, at)
    props.append((f"p26_heldout/{model}/attack_recall", tp, at, lo, hi))
    lo, hi = cp(fp, nn)
    props.append((f"p26_heldout/{model}/false_pos_rate", fp, nn, lo, hi))


# ---- 2.4b fail-safe before/after: trip & overflow rates, peak & post-release peak ----
p24b = os.path.join(FIG, "p24b_failsafe", "failsafe_modes.csv")
if os.path.exists(p24b):
    g = defaultdict(list)
    with open(p24b) as fh:
        for r in csv.DictReader(fh):
            g[(r["phase"], r["mode"])].append(r)
    for (ph, mode) in sorted(g):
        rows = g[(ph, mode)]
        n = len(rows)
        ktr = sum(1 for r in rows if int(r["tripped"]) == 1)
        lo, hi = cp(ktr, n); props.append((f"p24b/{ph}_{mode}/trip", ktr, n, lo, hi))
        kof = sum(1 for r in rows if int(r["reached120"]) == 1)
        lo, hi = cp(kof, n); props.append((f"p24b/{ph}_{mode}/overflow120", kof, n, lo, hi))
        peaks = [int(r["peak_cm"]) for r in rows]
        m, sd, mlo, mhi = tci(peaks); means.append((f"p24b/{ph}_{mode}/peak", n, m, sd, mlo, mhi, "cm"))
        prps = [int(r["post_release_peak"]) for r in rows]
        m, sd, mlo, mhi = tci(prps); means.append((f"p24b/{ph}_{mode}/post_release_peak", n, m, sd, mlo, mhi, "cm"))


# ---- 2.5b defended integrated: detection, trip, overflow rates + peak ----
p25b = os.path.join(FIG, "p25b_defended", "integrated_defended.csv")
if os.path.exists(p25b):
    g = defaultdict(list)
    with open(p25b) as fh:
        for r in csv.DictReader(fh):
            g[(r["netem"], r["mode"])].append(r)
    for (ne, mode) in sorted(g):
        rows = g[(ne, mode)]
        n = len(rows)
        kdet = sum(1 for r in rows if int(r["liveness_alarms"]) > 0)
        lo, hi = cp(kdet, n); props.append((f"p25b/{ne}_{mode}/liveness_detect", kdet, n, lo, hi))
        ktr = sum(1 for r in rows if int(r["watchdog_trips"]) > 0)
        lo, hi = cp(ktr, n); props.append((f"p25b/{ne}_{mode}/watchdog_trip", ktr, n, lo, hi))
        kof = sum(1 for r in rows if int(r["overflow120"]) == 1)
        lo, hi = cp(kof, n); props.append((f"p25b/{ne}_{mode}/overflow120", kof, n, lo, hi))
        peaks = [int(r["peak_cm"]) for r in rows if r["peak_cm"].lstrip("-").isdigit()]
        if peaks:
            m, sd, mlo, mhi = tci(peaks); means.append((f"p25b/{ne}_{mode}/peak", len(peaks), m, sd, mlo, mhi, "cm"))


# ---- 2.1 extension: port-lock + HMI-via-DPI vs adaptive FDI ----
p21 = os.path.join(FIG, "p21_ext", "p21_ext.csv")
if os.path.exists(p21):
    rows = list(csv.DictReader(open(p21)))
    if rows:
        n = len(rows)
        ko = sum(1 for r in rows if int(r["overflow100"]) > 0)
        lo, hi = cp(ko, n)
        props.append(("p21_ext/portlock_adaptive/overflow100", ko, n, lo, hi))
        kb = sum(1 for r in rows if int(r["attacker_blocked"]) > 0)
        lo, hi = cp(kb, n)
        props.append(("p21_ext/portlock_adaptive/attacker_blocked", kb, n, lo, hi))
        peaks = [int(r["peak_cm"]) for r in rows]
        m, sd, mlo, mhi = tci(peaks)
        means.append(("p21_ext/portlock_adaptive/peak", n, m, sd, mlo, mhi, "cm"))


# ---- write outputs ----
with open(os.path.join(OUT, "ci_p2_proportions.csv"), "w", newline="") as fh:
    w = csv.writer(fh)
    w.writerow(["label", "k", "n", "phat", "ci_lo", "ci_hi"])
    for label, k, n, lo, hi in props:
        ph = k / n if n else float("nan")
        w.writerow([label, k, n, f"{ph:.4f}", f"{lo:.4f}", f"{hi:.4f}"])

with open(os.path.join(OUT, "ci_p2_means.csv"), "w", newline="") as fh:
    w = csv.writer(fh)
    w.writerow(["label", "n", "mean", "sd", "ci_lo", "ci_hi", "unit"])
    for label, n, m, sd, lo, hi, unit in means:
        w.writerow([label, n, f"{m:.4f}", f"{sd:.4f}", f"{lo:.4f}", f"{hi:.4f}", unit])

# LaTeX table of all Phase 2 proportions
with open(os.path.join(OUT, "ci_p2_table.tex"), "w") as fh:
    fh.write("% Phase 2 Clopper-Pearson 95% CIs (auto-generated by stats_ci_p2.py)\n")
    fh.write("\\begin{tabular}{lrrl}\n\\hline\n")
    fh.write("Measurement & $k$ & $n$ & $\\hat p$ (95\\% CI) \\\\\n\\hline\n")
    for label, k, n, lo, hi in props:
        safe = label.replace("_", "\\_")
        fh.write(f"{safe} & {k} & {n} & {k/n:.3f} [{lo:.3f}, {hi:.3f}] \\\\\n")
    fh.write("\\hline\n\\end{tabular}\n")

print("=== PROPORTIONS (Clopper-Pearson 95%) ===")
for label, k, n, lo, hi in props:
    print(f"  {label:48s} {k:3d}/{n:<3d} = {k/n if n else float('nan'):.3f}  CI[{lo:.3f},{hi:.3f}]")
print("=== MEANS (Student-t 95%) ===")
for label, n, m, sd, lo, hi, unit in means:
    print(f"  {label:48s} n={n:<3d} mean={m:.3f}{unit} sd={sd:.3f}  CI[{lo:.3f},{hi:.3f}]")
print("\nwrote ci_p2_proportions.csv, ci_p2_means.csv")
