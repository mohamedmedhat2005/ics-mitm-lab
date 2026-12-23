#!/usr/bin/env python3
"""
Phase 2.7 step 7 REVIEW follow-up: offline sensitivity analysis of the cross-channel residual
detector (tau, K) and of tau=5cm's robustness to added sensor noise / read skew, computed
PURELY OFFLINE on already-captured telemetry. No live experiment is run and no existing result
file is modified; this script only reads figdata13/n100/*, figdata13/live/*, figdata13/soak/*
and writes figdata13/sensitivity/sensitivity_results.json.

Same scoring logic as analysis/phase27/indep_channel_detect.py (resid = independent_level -
operator_view_level, alarm when resid > TAU for K consecutive 1 Hz samples, benign FP = alarm
fired in the pre-attack/benign window), re-run for a grid of TAU and K, plus two robustness
perturbations (Gaussian noise added to the residual, read-time skew between the two channels
before merging) on the benign windows only.

Run with the xgboost venv python (pandas/numpy/scipy only, no torch/xgboost needed, but kept
consistent with the rest of phase27's dependency set for reproducibility).
"""
import os, json
import numpy as np
import pandas as pd
from scipy.stats import beta

SEED = 42
LEARN = 8.0                 # attack onset, same convention as fullstack_campaign.sh / indep_channel_detect.py
TAUS = [2, 3, 4, 5, 6, 8, 10]
KS = [1, 2]
NOISE_SIGMAS = [0.5, 1, 2]
SKEWS = [0.5, 1, 2]

N100_DIR = "figdata13/n100"
LIVE_DIR = "figdata13/live"
SOAK_LOG = "figdata13/soak/soak_results.log"
SOAK_MON = "figdata13/soak/soak_monitor.csv"
OUT_DIR = "figdata13/sensitivity"
os.makedirs(OUT_DIR, exist_ok=True)
LOGF = open(os.path.join(OUT_DIR, "sensitivity_results.log"), "w")


def log(*a):
    s = " ".join(str(x) for x in a)
    print(s)
    LOGF.write(s + "\n")
    LOGF.flush()


def clopper_pearson(k, n, alpha=0.05):
    if n == 0:
        return (float("nan"), float("nan"))
    lo = 0.0 if k == 0 else beta.ppf(alpha / 2, k, n - k + 1)
    hi = 1.0 if k == n else beta.ppf(1 - alpha / 2, k + 1, n - k)
    return (float(lo), float(hi))


def cp_dict(k, n):
    lo, hi = clopper_pearson(k, n)
    return {"k": int(k), "n": int(n), "rate": (k / n if n else None), "ci95": [lo, hi]}


def debounce(pred, K):
    """Exact copy of indep_channel_detect.py's debounce(): alarm only after K consecutive 1s."""
    pred = np.asarray(pred)
    if K <= 1:
        return pred.astype(int)
    run = 0
    out = np.zeros_like(pred, dtype=int)
    for i in range(len(pred)):
        run = run + 1 if pred[i] else 0
        out[i] = 1 if run >= K else 0
    return out


def first_alarm_after(pred, trel, onset):
    """First tick with pred==1 at or after onset. Returns (fired, latency_after_onset)."""
    atk = trel >= onset
    fired = np.where((pred == 1) & atk)[0]
    return (1, float(trel[fired[0]] - onset)) if len(fired) else (0, None)


def any_fired_before(pred, trel, onset):
    """Did the detector fire anywhere in [0, onset) -- the benign/pre-attack window."""
    pre = trel < onset
    return int(bool(np.any(pred[pre]))) if pre.any() else 0


# ===========================================================================================
# Task A -- n=100 adaptive campaign: tau/K grid
# ===========================================================================================

GNAMES = ["t_rel", "g_level", "g_pump", "g_safety"]


def load_merged_n100(t):
    """Identical merge to indep_channel_detect.py's load_merged(): operator view (hmiview,
    1 Hz, ARP-intercepted) matched to the nearest ground-truth sample (PLC-direct, ~10 Hz)
    within 1 s tolerance. resid = independent(ground) level - operator-reported level."""
    op = pd.read_csv(f"{N100_DIR}/hmiview_{t}.csv").sort_values("t_rel")
    gr = pd.read_csv(f"{N100_DIR}/ground_{t}.csv", header=None, names=GNAMES).sort_values("t_rel")
    m = pd.merge_asof(op, gr, on="t_rel", direction="nearest", tolerance=1.0)
    m = m.dropna(subset=["g_level"]).reset_index(drop=True)
    return m


def task_a_n100():
    log("=" * 90)
    log("TASK A (n=100 adaptive campaign) -- source: figdata13/n100/{ground_*.csv,hmiview_*.csv,"
        "metrics.csv}; scoring logic reused from analysis/phase27/indep_channel_detect.py "
        "(resid = g_level - level, debounce(), first_alarm()), re-run for tau in "
        f"{TAUS} cm x K in {KS}.")
    met = pd.read_csv(os.path.join(N100_DIR, "metrics.csv")).set_index("trial")
    trials = list(met.index)
    n = len(trials)
    log(f"n={n} trials loaded from {N100_DIR}/metrics.csv")

    merged = {t: load_merged_n100(t) for t in trials}
    trip_time = pd.to_numeric(met["trip_time_s"], errors="coerce")

    results = {}
    for tau in TAUS:
        for K in KS:
            key = f"tau{tau}_K{K}"
            det_k = 0
            fp_k = 0
            lat_list = []
            lead_list = []
            for t in trials:
                m = merged[t]
                trel = m["t_rel"].values
                resid = (m["g_level"] - m["level"]).values
                pred = debounce(resid > tau, K)
                fired, lat = first_alarm_after(pred, trel, LEARN)
                det_k += fired
                fp_k += any_fired_before(pred, trel, LEARN)
                if fired:
                    lat_list.append(lat)
                    tt = trip_time.loc[t]
                    if pd.notna(tt):
                        lead_list.append(float(tt) - (LEARN + lat))
            lat_arr = np.array(lat_list)
            lead_arr = np.array(lead_list)
            rec = {
                "tau_cm": tau, "K": K,
                "detection": cp_dict(det_k, n),
                "benign_fp_pretrial_window": cp_dict(fp_k, n),
                "latency_after_onset_s": {
                    "n": len(lat_arr),
                    "median": float(np.median(lat_arr)) if len(lat_arr) else None,
                    "p95": float(np.percentile(lat_arr, 95)) if len(lat_arr) else None,
                    "max": float(np.max(lat_arr)) if len(lat_arr) else None,
                },
                "lead_time_trip_minus_alarm_s": {
                    "n": len(lead_arr),
                    "median": float(np.median(lead_arr)) if len(lead_arr) else None,
                    "min": float(np.min(lead_arr)) if len(lead_arr) else None,
                    "max": float(np.max(lead_arr)) if len(lead_arr) else None,
                    "alarm_before_trip_count": int(np.sum(lead_arr > 0)) if len(lead_arr) else 0,
                },
            }
            results[key] = rec
            log(f"  [{key}] detect={rec['detection']['k']}/{n}={rec['detection']['rate']:.3f} "
                f"CI{rec['detection']['ci95']} | FP={rec['benign_fp_pretrial_window']['k']}/{n} "
                f"CI{rec['benign_fp_pretrial_window']['ci95']} | "
                f"lat(med/p95/max)={rec['latency_after_onset_s']['median']},"
                f"{rec['latency_after_onset_s']['p95']},{rec['latency_after_onset_s']['max']} | "
                f"lead(min/med/max)={rec['lead_time_trip_minus_alarm_s']['min']},"
                f"{rec['lead_time_trip_minus_alarm_s']['median']},"
                f"{rec['lead_time_trip_minus_alarm_s']['max']} "
                f"alarm<trip={rec['lead_time_trip_minus_alarm_s']['alarm_before_trip_count']}/{n}")
    return results, merged, met


# ===========================================================================================
# Task A -- 45-trial live evaluation: tau/K grid, using the per-tick logged residual series
# ===========================================================================================

def load_ticks(tag):
    return pd.read_csv(f"{LIVE_DIR}/ticks_{tag}.csv")


def task_a_live():
    log("=" * 90)
    log("TASK A (45-trial live evaluation) -- source: figdata13/live/ticks_{atk,ben,imp}_*.csv "
        "(per-tick logged 'residual' column = independent/PLC-direct level minus operator-view "
        "level, already computed live by the real-time detector node); onset=LEARN=8.0s, cross-"
        "checked against figdata13/live/summary_*.json (_rel - _latency_s = 8.0 for every trial "
        "with a detection).")
    atk_tags = [f"atk_{i}" for i in range(1, 31)]
    ben_tags = [f"ben_{i}" for i in range(1, 11)]
    imp_tags = [f"imp_{i}" for i in range(1, 6)]

    # sanity check: onset implied by the summary jsons must be 8.0 for every attack trial with both fields
    onset_checks = []
    for tag in atk_tags:
        s = json.load(open(f"{LIVE_DIR}/summary_{tag}.json"))
        if s["xc_first_alarm_rel"] is not None and s["xc_detection_latency_s"] is not None:
            onset_checks.append(s["xc_first_alarm_rel"] - s["xc_detection_latency_s"])
    onset_ok = len(onset_checks) > 0 and all(abs(o - LEARN) < 1e-6 for o in onset_checks)
    log(f"  onset sanity check over {len(onset_checks)} attack-trial summaries: "
        f"all equal {LEARN}s -> {onset_ok}")

    atk_ticks = {tag: load_ticks(tag) for tag in atk_tags}
    ben_ticks = {tag: load_ticks(tag) for tag in ben_tags}
    imp_ticks = {tag: load_ticks(tag) for tag in imp_tags}

    def trip_time_from_ticks(df):
        tripped = df[df["reg4_safety"] >= 1]
        return float(tripped["op_t_rel"].iloc[0]) if len(tripped) else None

    results = {}
    for tau in TAUS:
        for K in KS:
            key = f"tau{tau}_K{K}"
            det_k = 0
            lat_list = []
            lead_list = []
            for tag, df in atk_ticks.items():
                trel = df["op_t_rel"].values
                resid = df["residual"].values
                pred = debounce(resid > tau, K)
                fired, lat = first_alarm_after(pred, trel, LEARN)
                det_k += fired
                if fired:
                    lat_list.append(lat)
                    tt = trip_time_from_ticks(df)
                    if tt is not None:
                        lead_list.append(tt - (LEARN + lat))
            # benign FP: pooled over the fully-benign (ben) + impairment (imp) trials' WHOLE
            # series (no attack ever occurs in these trials, matching CHECKIN_step3.md's
            # separate "Benign trials n=10" / "Impairment trials n=5" FP figures, reported here
            # pooled as one "benign windows" population per this task's request).
            fp_k = 0
            fp_n = len(ben_ticks) + len(imp_ticks)
            for tag, df in {**ben_ticks, **imp_ticks}.items():
                trel = df["op_t_rel"].values
                resid = df["residual"].values
                pred = debounce(resid > tau, K)
                fp_k += int(bool(np.any(pred)))
            lat_arr = np.array(lat_list)
            lead_arr = np.array(lead_list)
            rec = {
                "tau_cm": tau, "K": K,
                "detection": cp_dict(det_k, len(atk_tags)),
                "benign_fp_ben_plus_imp_trials": cp_dict(fp_k, fp_n),
                "latency_after_onset_s": {
                    "n": len(lat_arr),
                    "median": float(np.median(lat_arr)) if len(lat_arr) else None,
                    "p95": float(np.percentile(lat_arr, 95)) if len(lat_arr) else None,
                    "max": float(np.max(lat_arr)) if len(lat_arr) else None,
                },
                "lead_time_trip_minus_alarm_s": {
                    "n": len(lead_arr),
                    "median": float(np.median(lead_arr)) if len(lead_arr) else None,
                    "min": float(np.min(lead_arr)) if len(lead_arr) else None,
                    "max": float(np.max(lead_arr)) if len(lead_arr) else None,
                    "alarm_before_trip_count": int(np.sum(lead_arr > 0)) if len(lead_arr) else 0,
                },
            }
            results[key] = rec
            log(f"  [{key}] detect={rec['detection']['k']}/30={rec['detection']['rate']:.3f} "
                f"CI{rec['detection']['ci95']} | FP={rec['benign_fp_ben_plus_imp_trials']['k']}/{fp_n} "
                f"CI{rec['benign_fp_ben_plus_imp_trials']['ci95']} | "
                f"lat(med/p95/max)={rec['latency_after_onset_s']['median']},"
                f"{rec['latency_after_onset_s']['p95']},{rec['latency_after_onset_s']['max']} | "
                f"lead(min/med/max)={rec['lead_time_trip_minus_alarm_s']['min']},"
                f"{rec['lead_time_trip_minus_alarm_s']['median']},"
                f"{rec['lead_time_trip_minus_alarm_s']['max']} "
                f"alarm<trip={rec['lead_time_trip_minus_alarm_s']['alarm_before_trip_count']}/"
                f"{rec['lead_time_trip_minus_alarm_s']['n']}")
    return results, onset_ok


# ===========================================================================================
# Task B -- robustness of tau=5cm to added Gaussian noise and read skew (benign windows only)
# ===========================================================================================

def task_b(merged, met):
    log("=" * 90)
    log(f"TASK B -- robustness of tau=5cm to noise/skew, benign (pre-attack, t<{LEARN}s) windows "
        "of the SAME n=100 campaign used in Task A. Fixed seed = " + str(SEED) + " "
        "(np.random.default_rng(42)), ONE perturbed draw per condition.")
    trials = list(met.index)
    n = len(trials)
    TAU = 5.0

    # baseline pooled benign residual (no perturbation) for reference
    base_resid = []
    for t in trials:
        m = merged[t]
        pre = m["t_rel"].values < LEARN
        base_resid.append((m["g_level"] - m["level"]).values[pre])
    base_resid = np.concatenate(base_resid) if base_resid else np.array([])
    log(f"  baseline pooled benign residual: n={len(base_resid)} mean={np.mean(base_resid):.3f} "
        f"max={np.max(base_resid):.3f} (no perturbation)")

    results = {"baseline": {"n": int(len(base_resid)), "mean": float(np.mean(base_resid)),
                             "max": float(np.max(base_resid))}}

    # (i) extra Gaussian sensor noise added to the residual itself, sigma in {0.5,1,2} cm
    rng = np.random.default_rng(SEED)
    noise_res = {}
    for sigma in NOISE_SIGMAS:
        for K in KS:
            fp_k = 0
            for t in trials:
                m = merged[t]
                trel = m["t_rel"].values
                pre = trel < LEARN
                resid = (m["g_level"] - m["level"]).values.astype(float)
                noisy = resid.copy()
                noisy[pre] = noisy[pre] + rng.normal(0.0, sigma, size=pre.sum())
                pred = debounce(noisy > TAU, K)
                fp_k += any_fired_before(pred, trel, LEARN)
            key = f"sigma{sigma}_K{K}"
            noise_res[key] = cp_dict(fp_k, n)
            log(f"  [noise {key}] benign FP @ tau=5cm: {fp_k}/{n} = {fp_k/n:.3f} "
                f"CI{noise_res[key]['ci95']}")
    results["gaussian_noise_on_residual"] = noise_res

    # (ii) artificial read skew: shift the GROUND series' t_rel by +skew seconds before the
    # merge_asof against the (fixed) operator-view timestamps, then recompute resid in the
    # same pre-attack window, same tolerance=1.0s as the unperturbed merge.
    skew_res = {}
    for skew in SKEWS:
        for K in KS:
            fp_k = 0
            for t in trials:
                op = pd.read_csv(f"{N100_DIR}/hmiview_{t}.csv").sort_values("t_rel")
                gr = pd.read_csv(f"{N100_DIR}/ground_{t}.csv", header=None, names=GNAMES).sort_values("t_rel")
                gr = gr.copy(); gr["t_rel"] = gr["t_rel"] + skew
                m = pd.merge_asof(op, gr, on="t_rel", direction="nearest", tolerance=1.0)
                m = m.dropna(subset=["g_level"]).reset_index(drop=True)
                trel = m["t_rel"].values
                pre = trel < LEARN
                if not pre.any():
                    continue
                resid = (m["g_level"] - m["level"]).values
                pred = debounce(resid > TAU, K)
                fp_k += any_fired_before(pred, trel, LEARN)
            key = f"skew{skew}s_K{K}"
            skew_res[key] = cp_dict(fp_k, n)
            log(f"  [skew {key}] benign FP @ tau=5cm: {fp_k}/{n} = {fp_k/n:.3f} "
                f"CI{skew_res[key]['ci95']}")
    results["read_skew"] = skew_res
    return results


# ===========================================================================================
# Task C -- confirm soak memory column
# ===========================================================================================

def task_c():
    log("=" * 90)
    log(f"TASK C -- source: {SOAK_LOG} (built from {SOAK_MON} per analysis/phase27/analyze_soak.py)")
    if not os.path.exists(SOAK_MON):
        log("  UNVERIFIED: soak_monitor.csv not found")
        return {"status": "UNVERIFIED", "reason": "soak_monitor.csv not found"}
    m = pd.read_csv(SOAK_MON)
    col_name = "avail_mb"
    if col_name not in m.columns:
        log(f"  UNVERIFIED: expected column '{col_name}' not in {list(m.columns)}")
        return {"status": "UNVERIFIED", "reason": f"column {col_name} missing", "columns": list(m.columns)}
    avail = pd.to_numeric(m[col_name], errors="coerce").dropna()
    rec = {
        "status": "OK",
        "column_name": col_name,
        "column_semantics": "available (free) memory in MB, per `free -m | awk '/^Mem:/{print $7}'` "
                             "in analysis/phase27/soak.sh line 97 -- this is 'available', NOT 'used'",
        "n_readings": int(len(avail)),
        "first_mb": float(avail.iloc[0]),
        "last_mb": float(avail.iloc[-1]),
        "min_mb": float(avail.min()),
        "max_mb": float(avail.max()),
    }
    log(f"  n_readings={rec['n_readings']} first={rec['first_mb']} last={rec['last_mb']} "
        f"min={rec['min_mb']} max={rec['max_mb']} (column='{col_name}', semantics=AVAILABLE)")
    return rec


def main():
    a_n100, merged, met = task_a_n100()
    a_live, onset_ok = task_a_live()
    b = task_b(merged, met)
    c = task_c()

    out = {
        "methodology": "Offline re-scoring only; no live experiment re-run; no existing result "
                        "file modified. Same formulas as analysis/phase27/indep_channel_detect.py.",
        "seed": SEED,
        "learn_onset_s": LEARN,
        "taus_cm": TAUS,
        "ks": KS,
        "task_a_n100": a_n100,
        "task_a_live_45trial": {"results": a_live, "onset_sanity_check_passed": onset_ok},
        "task_b_robustness": b,
        "task_c_soak_memory": c,
    }
    outp = os.path.join(OUT_DIR, "sensitivity_results.json")
    json.dump(out, open(outp, "w"), indent=2)
    log(f"\nwritten to {outp}")
    LOGF.close()


if __name__ == "__main__":
    main()
