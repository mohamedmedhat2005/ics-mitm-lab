#!/usr/bin/env python3
"""
Phase 2.9 Experiment 17 (reviewer item 17): two-sided cross-channel test |rho| > tau vs the
deployed one-sided rho = x_r - x_o > tau. OFFLINE on existing recordings; writes only
figdata14/exp17/. tau=5, K=1, nothing retuned. Pre-registered in figdata14/PREREG_exp17.md.

rho = x_r - x_o, x_r = off-path loopback truth (ground), x_o = operator level (hmiview).
Evaluated at the native off-path sampling cadence: each off-path truth sample (ground, ~10 Hz)
is compared against the most recent operator reading via merge_asof(backward, tol=1.0s) -- still
no look-ahead (no future x_o), but it does NOT downsample to the ~1 Hz operator cadence, so the
benign |rho| distribution reflects the true off-path resolution (peak 3 cm, not the 2 cm an
operator-cadence merge would report). Detection = any alarm at t_rel >= onset.
"""
import os, json, glob
import numpy as np
import pandas as pd
from scipy.stats import beta

ONSET = 8.0
TAU = 5.0
OUT = "figdata14/exp17"
os.makedirs(OUT, exist_ok=True)
LOGF = open(os.path.join(OUT, "exp17.log"), "w")
GN = ["t_rel", "x_r", "g_pump", "g_safety"]

ADAPTIVE = {"multi_reg": "figdata13/n100", "hb_perfect": "figdata14/n100_hb_perfect",
            "poll_sync": "figdata14/n100_poll_sync"}
EXP14_ATTACK_ARMS = ["bias_-5_combined", "bias_-5_limit-only", "delay_2s_combined",
                     "delay_2s_limit-only", "drift_0.5_combined", "drift_0.5_limit-only",
                     "drift_1.0_combined", "drift_1.0_limit-only", "frozen_combined",
                     "frozen_limit-only"]


def log(*a):
    s = " ".join(str(x) for x in a); print(s); LOGF.write(s + "\n"); LOGF.flush()


def cp(k, n):
    if n == 0:
        return [None, None]
    return [0.0 if k == 0 else float(beta.ppf(.025, k, n - k + 1)),
            1.0 if k == n else float(beta.ppf(.975, k + 1, n - k))]


def load_rho(op_path, gr_path):
    """Return (t_rel array, rho array) at off-path cadence. rho = x_r - x_o: each off-path truth
    sample (ground, left) takes the most recent operator level via merge_asof backward tol=1s
    (no look-ahead). Evaluating at the native off-path rate (not downsampled to operator cadence)
    is how the loopback IDS observes, and keeps the |rho| distribution at full resolution."""
    d = pd.read_csv(op_path).sort_values("t_rel")
    g = pd.read_csv(gr_path, header=None, names=GN).sort_values("t_rel")
    m = pd.merge_asof(g[["t_rel", "x_r"]], d[["t_rel", "level"]], on="t_rel",
                      direction="backward", tolerance=1.0)
    m = m.dropna(subset=["x_r", "level"]).reset_index(drop=True)
    return m["t_rel"].values, (m["x_r"] - m["level"]).values.astype(float)


# ---------- attack recall ----------
def recall(trials_rho, label):
    """trials_rho: list of (t_rel, rho). Returns one- vs two-sided detection k/n at t>=onset."""
    n = len(trials_rho); k1 = k2 = 0
    for trel, rho in trials_rho:
        post = trel >= ONSET
        k1 += int((rho[post] > TAU).any())
        k2 += int((np.abs(rho[post]) > TAU).any())
    log(f"  [{label}] recall n={n}: one-sided {k1}/{n}={k1/n:.3f} CP{[round(x,3) for x in cp(k1,n)]}"
        f" | two-sided {k2}/{n}={k2/n:.3f} CP{[round(x,3) for x in cp(k2,n)]}")
    return {"n": n, "one_sided": {"k": k1, "cp95": cp(k1, n)},
            "two_sided": {"k": k2, "cp95": cp(k2, n)}}


# ---------- benign false alarms ----------
def benign_fp(trials_rho, label, window=None):
    """window: None = whole trial; 'pre' = rows with t_rel<onset. Returns trial- and row-level FP
    for one- and two-sided, plus the |rho| / signed-rho stats for the benign rows used."""
    t1 = t2 = tr_n = 0          # trial-level
    r1 = r2 = r_n = 0           # row-level
    allabs, allsigned = [], []
    for trel, rho in trials_rho:
        if window == "pre":
            m = trel < ONSET
            rho = rho[m]
        if len(rho) == 0:
            continue
        tr_n += 1
        t1 += int((rho > TAU).any())
        t2 += int((np.abs(rho) > TAU).any())
        r1 += int((rho > TAU).sum())
        r2 += int((np.abs(rho) > TAU).sum())
        r_n += len(rho)
        allabs.extend(np.abs(rho).tolist()); allsigned.extend(rho.tolist())
    a = np.array(allabs); s = np.array(allsigned)
    stats = {"abs_max": float(a.max()) if len(a) else None,
             "abs_p95": float(np.percentile(a, 95)) if len(a) else None,
             "abs_p99": float(np.percentile(a, 99)) if len(a) else None,
             "signed_min": float(s.min()) if len(s) else None,
             "signed_max": float(s.max()) if len(s) else None,
             "margin_to_tau_cm": float(TAU - a.max()) if len(a) else None}
    res = {"trials": tr_n, "rows": r_n,
           "trial_fp": {"one_sided": {"k": t1, "cp95": cp(t1, tr_n)},
                        "two_sided": {"k": t2, "cp95": cp(t2, tr_n)}},
           "row_fp": {"one_sided": {"k": r1, "cp95": cp(r1, r_n)},
                      "two_sided": {"k": r2, "cp95": cp(r2, r_n)}},
           "rho_stats": stats}
    log(f"  [{label}] benign trials={tr_n} rows={r_n}: "
        f"trial FP one={t1} two={t2} | row FP one={r1}/{r_n} two={r2}/{r_n} | "
        f"|rho| max={stats['abs_max']} p99={stats['abs_p99']} signed_min={stats['signed_min']} "
        f"margin={stats['margin_to_tau_cm']}")
    return res, allabs, allsigned


def main():
    log("=" * 92)
    log("EXPERIMENT 17 -- two-sided |rho|>tau vs one-sided rho>tau cross-channel test (tau=5, K=1)")
    log("=" * 92)
    results = {"tau": TAU, "onset_s": ONSET, "k_debounce": 1}

    # ---- attack recall: 300 adaptive (primary) ----
    log("\n-- ATTACK RECALL --")
    adaptive = []
    for p, d in ADAPTIVE.items():
        for t in range(1, 101):
            adaptive.append(load_rho(f"{d}/hmiview_{t}.csv", f"{d}/ground_{t}.csv"))
    results["recall_adaptive_300"] = recall(adaptive, "adaptive 300")

    # ---- attack recall: Exp14 attack arms (secondary) ----
    ex14_atk = []
    for arm in EXP14_ATTACK_ARMS:
        for f in sorted(glob.glob(f"figdata14/exp14_{arm}/ground_*.csv")):
            t = os.path.basename(f).split("_")[1].split(".")[0]
            op = f"figdata14/exp14_{arm}/hmiview_{t}.csv"
            if os.path.exists(op):
                ex14_atk.append(load_rho(op, f))
    results["recall_exp14_attack_arms"] = recall(ex14_atk, "exp14 attack arms")

    # ---- benign FP: every benign source ----
    log("\n-- BENIGN FALSE ALARMS --")
    soak = [load_rho(f"figdata13/soak/hmiview_soak_{i}.csv", f"figdata13/soak/ground_soak_{i}.csv")
            for i in range(0, 30)]
    live = [load_rho(f"figdata13/live/hmiview_{k}_{i}.csv", f"figdata13/live/ground_{k}_{i}.csv")
            for k, n in (("ben", 10), ("imp", 5)) for i in range(1, n + 1)]
    ex14_ben = [load_rho(f.replace("ground_", "hmiview_"), f)
                for f in sorted(glob.glob("figdata14/exp14_benign_ctrl/ground_*.csv"))]

    pooled_abs, pooled_signed = [], []
    bench = {}
    bench["soak"], a, s = benign_fp(soak, "soak"); pooled_abs += a; pooled_signed += s
    bench["adaptive_preattack"], a, s = benign_fp(adaptive, "adaptive pre-attack (t<onset)", window="pre")
    pooled_abs += a; pooled_signed += s
    bench["exp14_benign_ctrl"], a, s = benign_fp(ex14_ben, "exp14 benign_ctrl"); pooled_abs += a; pooled_signed += s
    bench["live_ben_imp"], a, s = benign_fp(live, "live ben+imp"); pooled_abs += a; pooled_signed += s
    results["benign"] = bench

    # pooled benign across ALL sources (stats from pooled rows; FP summed from per-source counts)
    pa = np.array(pooled_abs); ps = np.array(pooled_signed)
    # pooled trial/row FP = sum across sources
    def agg(key, side, level):
        return sum(bench[src][level][side][key] for src in bench)
    tr_n = sum(bench[src]["trials"] for src in bench)
    r_n = sum(bench[src]["rows"] for src in bench)
    pooled = {
        "trials": tr_n, "rows": r_n,
        "trial_fp": {"one_sided": {"k": agg("k", "one_sided", "trial_fp"), "cp95": cp(agg("k", "one_sided", "trial_fp"), tr_n)},
                     "two_sided": {"k": agg("k", "two_sided", "trial_fp"), "cp95": cp(agg("k", "two_sided", "trial_fp"), tr_n)}},
        "row_fp": {"one_sided": {"k": agg("k", "one_sided", "row_fp"), "cp95": cp(agg("k", "one_sided", "row_fp"), r_n)},
                   "two_sided": {"k": agg("k", "two_sided", "row_fp"), "cp95": cp(agg("k", "two_sided", "row_fp"), r_n)}},
        "rho_stats": {"abs_max": float(pa.max()), "abs_p95": float(np.percentile(pa, 95)),
                      "abs_p99": float(np.percentile(pa, 99)), "abs_p999": float(np.percentile(pa, 99.9)),
                      "signed_min": float(ps.min()), "signed_max": float(ps.max()),
                      "margin_to_tau_cm": float(TAU - pa.max())},
    }
    results["benign_pooled"] = pooled
    log(f"\n  [POOLED benign] trials={tr_n} rows={r_n}: "
        f"trial FP one={pooled['trial_fp']['one_sided']['k']} two={pooled['trial_fp']['two_sided']['k']}"
        f" | row FP one={pooled['row_fp']['one_sided']['k']}/{r_n} two={pooled['row_fp']['two_sided']['k']}/{r_n}")
    log(f"  [POOLED benign] |rho| max={pooled['rho_stats']['abs_max']} p95={pooled['rho_stats']['abs_p95']}"
        f" p99={pooled['rho_stats']['abs_p99']} p99.9={pooled['rho_stats']['abs_p999']}"
        f" | signed_min={pooled['rho_stats']['signed_min']} margin_to_tau={pooled['rho_stats']['margin_to_tau_cm']}")

    json.dump(results, open(os.path.join(OUT, "exp17_results.json"), "w"), indent=2)
    log(f"\nwritten to {OUT}/exp17_results.json")
    LOGF.close()


if __name__ == "__main__":
    main()
