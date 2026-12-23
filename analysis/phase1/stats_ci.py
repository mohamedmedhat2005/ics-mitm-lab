#!/usr/bin/env python3
"""
Phase 1.2 - Confidence intervals for every reported result.

  * Binomial k/n results  -> exact 95% Clopper-Pearson interval (scipy.stats.beta).
  * mean +/- sd results   -> n and 95% t-interval, computed from the RAW per-trial
                             CSVs under figdata11/ (never from a rounded summary).

Every row is tagged NEW (re-measured this session, Phase 2.0) or OLD (retained
prior result) with its source file. Negative results are kept, not hidden.

Outputs:
  analysis/phase1/ci_proportions.csv
  analysis/phase1/ci_means.csv
  analysis/phase1/ci_table.tex
"""
import csv, os, math
from scipy.stats import beta, t

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
FIG = os.path.join(ROOT, "figdata11")


def clopper_pearson(k, n, alpha=0.05):
    """Exact two-sided 95% CI for a binomial proportion."""
    lo = 0.0 if k == 0 else beta.ppf(alpha / 2, k, n - k + 1)
    hi = 1.0 if k == n else beta.ppf(1 - alpha / 2, k + 1, n - k)
    return lo, hi


# ---- (A) binomial results: (label, k, n, NEW/OLD, source) -------------------
PROPORTIONS = [
    # --- NEW, Phase 2.0 (raw logs under figdata11/) ---
    ("Anti-ARP detection rate",            30, 30, "NEW", "figdata11/antiarp/attack_latency.csv"),
    ("Anti-ARP benign false alarms",        0, 40, "NEW", "figdata11/antiarp/benign.csv"),
    ("Liveness detection (static replay)",  30, 30, "NEW", "figdata11/liveness_latency/latency_precise.csv"),
    ("Interlock trips (delivered attacks)", 29, 29, "NEW", "figdata11/interlock_v2/latency_v2.csv"),
    ("Interlock trips (inconclusive=fail)", 29, 30, "NEW", "figdata11/interlock_v2/latency_v2.csv"),
    ("Interlock benign false trips",         0, 340, "NEW", "figdata11/interlock/soak_meta.txt (340 polls, 0 trip lines in soak_watchdog.log)"),
    ("DPI authorized writes reached",       60, 60, "NEW", "figdata11/dpi_soak/dpi_soak.csv"),
    ("DPI benign false blocks",              0, 60, "NEW", "figdata11/dpi_soak/dpi_soak.csv"),
    ("Liveness fail-open fix alarms (FIX=1)", 5,  5, "NEW", "figdata11/failopen_v3/"),
    ("Liveness fail-open ORIGINAL alarms",   0,  5, "NEW", "figdata11/failopen_v3/"),
    # --- OLD, retained prior results (CLAUDE_HANDOFF.md) ---
    ("Liveness detection static (prior)",   15, 15, "OLD", "CLAUDE_HANDOFF.md L38"),
    ("Liveness adaptive evaded (prior, neg)", 0, 15, "OLD", "CLAUDE_HANDOFF.md L38"),
    ("Liveness soak false alarms (prior)",   0, 3591, "OLD", "CLAUDE_HANDOFF.md L38"),
    ("Liveness restart false alarms (prior)",0, 205, "OLD", "CLAUDE_HANDOFF.md L38"),
    ("Interlock isolated trips (prior)",    30, 30, "OLD", "CLAUDE_HANDOFF.md L39"),
    ("Interlock benign false trips (prior)", 0, 300, "OLD", "CLAUDE_HANDOFF.md L39"),
    ("DPI unauthorized blocked (prior)",    12, 12, "OLD", "CLAUDE_HANDOFF.md L42"),
    ("DPI authorized passed (prior)",        8,  8, "OLD", "CLAUDE_HANDOFF.md L42"),
    ("DPI benign soak (prior)",              0, 50, "OLD", "CLAUDE_HANDOFF.md L42"),
    ("Anti-ARP detection (prior)",          20, 20, "OLD", "CLAUDE_HANDOFF.md L45"),
    ("Integrated naive liveness (NOT netem)", 30, 30, "OLD", "CLAUDE_HANDOFF.md L40-41"),
    ("Integrated adaptive liveness evaded (neg)", 0, 30, "OLD", "CLAUDE_HANDOFF.md L40-41"),
    ("Integrated adaptive interlock (inconcl=fail)", 29, 30, "OLD", "CLAUDE_HANDOFF.md L40-41"),
]


def read_col(path, col, pred=None):
    vals = []
    with open(os.path.join(ROOT, path)) as f:
        for row in csv.DictReader(f):
            if pred and not pred(row):
                continue
            vals.append(float(row[col]))
    return vals


# ---- (B) mean results from RAW per-trial CSVs -------------------------------
def t_interval(vals, alpha=0.05):
    n = len(vals)
    m = sum(vals) / n
    sd = math.sqrt(sum((x - m) ** 2 for x in vals) / (n - 1)) if n > 1 else 0.0
    half = t.ppf(1 - alpha / 2, n - 1) * sd / math.sqrt(n) if n > 1 else float("nan")
    return n, m, sd, m - half, m + half


MEANS = [
    ("Liveness alarm latency (s)", "NEW", "figdata11/liveness_latency/latency_precise.csv",
     lambda: read_col("figdata11/liveness_latency/latency_precise.csv", "latency_s")),
    ("Interlock detect->command latency (s)", "NEW", "figdata11/interlock_v2/latency_v2.csv",
     lambda: read_col("figdata11/interlock_v2/latency_v2.csv", "latency_s",
                      pred=lambda r: r["tripped"] == "1")),
    ("Anti-ARP detection latency (s)", "NEW", "figdata11/antiarp/attack_latency.csv",
     lambda: read_col("figdata11/antiarp/attack_latency.csv", "latency_s")),
]


def main():
    # proportions
    prop_rows = []
    print("== 95% Clopper-Pearson intervals ==")
    for label, k, n, tag, src in PROPORTIONS:
        lo, hi = clopper_pearson(k, n)
        prop_rows.append([label, tag, k, n, f"{k/n:.4f}", f"{lo:.4f}", f"{hi:.4f}", src])
        print(f"  [{tag}] {label:42s} {k:>4}/{n:<4} = {k/n:6.3f}  CI[{lo:.3f},{hi:.3f}]")
    with open(os.path.join(HERE, "ci_proportions.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["result", "tag", "k", "n", "phat", "ci_lo", "ci_hi", "source"])
        w.writerows(prop_rows)

    # means
    mean_rows = []
    print("\n== 95% t-intervals for means (from raw per-trial data) ==")
    for label, tag, src, getter in MEANS:
        vals = getter()
        n, m, sd, lo, hi = t_interval(vals)
        mean_rows.append([label, tag, n, f"{m:.4f}", f"{sd:.4f}", f"{lo:.4f}", f"{hi:.4f}", src])
        print(f"  [{tag}] {label:40s} n={n:<3} mean={m:.4f} sd={sd:.4f} CI[{lo:.3f},{hi:.3f}]")
    with open(os.path.join(HERE, "ci_means.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["result", "tag", "n", "mean", "sd", "ci_lo", "ci_hi", "source"])
        w.writerows(mean_rows)

    # LaTeX
    with open(os.path.join(HERE, "ci_table.tex"), "w") as f:
        f.write("% Phase 1.2 - auto-generated, do not hand-edit numbers\n")
        f.write("\\begin{tabular}{llrrl}\n\\hline\n")
        f.write("Result & Set & $k/n$ or $n$ & Point & 95\\% CI \\\\\n\\hline\n")
        for label, tag, k, n, ph, lo, hi, src in prop_rows:
            f.write(f"{label} & {tag} & {k}/{n} & {ph} & [{lo}, {hi}] \\\\\n")
        f.write("\\hline\n")
        for label, tag, n, m, sd, lo, hi, src in mean_rows:
            f.write(f"{label} & {tag} & {n} & {m}$\\pm${sd} & [{lo}, {hi}] \\\\\n")
        f.write("\\hline\n\\end{tabular}\n")
    print(f"\nwrote: ci_proportions.csv, ci_means.csv, ci_table.tex  (in {HERE})")


if __name__ == "__main__":
    main()
