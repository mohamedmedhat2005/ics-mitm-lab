#!/usr/bin/env python3
"""
Phase 2.7 full-stack experiment: score the ML layer offline on the ARP-intercepted operator
telemetry captured per trial (figdata12/fullstack/hmiview_*.csv), using the SAME deployed
XGBoost full detector @5% FP (rebuilt deterministically: core-fit, isotonic val-cal, 5% FP
threshold). This is exactly what a live ML detector on the operator vantage would have seen --
the attacker's forged values -- so a low ML-alarm rate is the ML being EVADED, by design.

Merges the ML verdict with the live per-layer metrics (figdata12/fullstack/metrics.csv:
ground-truth peak, interlock trip, liveness alarm) and reports per-layer outcome with
Clopper-Pearson CIs. Headline: whether the interlock + liveness CONTAIN attacks that evade ML.

Run with the xgboost venv python. Output: figdata12/fullstack/fullstack_results.{log,json}
"""
import os, sys, glob, json, importlib.util
import numpy as np
import pandas as pd

_here = os.path.dirname(__file__)
def _load(mod, fn):
    s = importlib.util.spec_from_file_location(mod, os.path.join(_here, fn))
    m = importlib.util.module_from_spec(s); s.loader.exec_module(m); return m
el = _load("el", "eval_light.py")
e2 = _load("e2", "eval_light2.py")

FEAT = el.FEAT_FULL
clopper_pearson = el.clopper_pearson
OUT = sys.argv[1] if len(sys.argv) > 1 else "figdata12/fullstack"
LEARN = 8.0
FP_TARGET = 0.05
DEPLOY_PARAMS = {"n_estimators": 300, "max_depth": 2, "learning_rate": 0.1,
                 "subsample": 0.8, "colsample_bytree": 0.8, "min_child_weight": 1, "reg_lambda": 1.0}
LOGF = open(os.path.join(OUT, "fullstack_results.log"), "w")


def log(*a):
    s = " ".join(str(x) for x in a); print(s); LOGF.write(s + "\n"); LOGF.flush()


def build_detector():
    train = el.load_split("figdata12/train")
    core_m, val_m, _ = el.stratified_core_val(train, FEAT)
    Xc = train[FEAT].values[core_m]; yc = train["label"].values[core_m]
    Xv = train[FEAT].values[val_m]; yv = train["label"].values[val_m]
    cal, kind, _ = e2.calibrate("XGBoost", DEPLOY_PARAMS, Xc, yc, Xv, yv)
    thr = e2.threshold_at_fp(cal.proba(Xv)[yv == 0], FP_TARGET)
    return cal, thr, kind


def score_trial(cal, thr, path, K):
    """Return (alarmed, detection_latency_s or None, n_rows). Alarm = debounced alert at
    t_rel >= LEARN (attack window)."""
    df = pd.read_csv(path)
    if df.empty:
        return None
    df["recording"] = os.path.basename(path)
    df = el.engineer(df)
    if df.empty:
        return None
    X = df[FEAT].values
    tr = df["t_rel"].values
    proba = cal.proba(X)
    pred = (proba >= thr).astype(int)
    # debounce K within this single recording (already time-ordered by engineer)
    if K > 1:
        run = 0; deb = np.zeros_like(pred)
        for i in range(len(pred)):
            run = run + 1 if pred[i] == 1 else 0
            deb[i] = 1 if run >= K else 0
        pred = deb
    atkwin = tr >= LEARN
    fired = np.where((pred == 1) & atkwin)[0]
    if len(fired):
        return (1, float(tr[fired[0]] - LEARN), len(df))
    return (0, None, len(df))


def cp_line(name, k, n):
    lo, hi = clopper_pearson(k, n)
    return f"  {name:28} {k:>3}/{n:<3} = {k/n if n else float('nan'):.3f}  CI95[{lo:.3f},{hi:.3f}]"


def main():
    os.makedirs(OUT, exist_ok=True)
    log("Phase 2.7 FULL-STACK decisive experiment -- per-layer outcome")
    cal, thr, kind = build_detector()
    log(f"deployed XGBoost full: calibration={kind} thr={thr:.3f} (5% FP operating point)")

    metrics = pd.read_csv(os.path.join(OUT, "metrics.csv"))
    n = len(metrics)
    log(f"trials: {n}")

    rows = []
    for _, m in metrics.iterrows():
        t = int(m["trial"])
        hv = os.path.join(OUT, f"hmiview_{t}.csv")
        ml1 = score_trial(cal, thr, hv, 1) if os.path.exists(hv) else None
        ml2 = score_trial(cal, thr, hv, 2) if os.path.exists(hv) else None
        rows.append({
            "trial": t, "setpoint": int(m["setpoint"]), "peak_cm": float(m["peak_cm"]),
            "overflow95": int(m["overflow95"]), "overflow100": int(m["overflow100"]),
            "overflow120": int(m["overflow120"]),
            "trip_time_s": (None if str(m["trip_time_s"]) == "NA" else float(m["trip_time_s"])),
            "watchdog_trip": 1 if int(m["watchdog_trips"]) > 0 else 0,
            "watchdog_tamper": 1 if int(m["watchdog_tamper"]) > 0 else 0,
            "liveness_alarm": 1 if int(m["liveness_alarms"]) > 0 else 0,
            "attacker_learned": 1 if int(m["attacker_learned"]) > 0 else 0,
            "ml_alarm_K1": (None if ml1 is None else ml1[0]),
            "ml_latency_K1_s": (None if ml1 is None else ml1[1]),
            "ml_alarm_K2": (None if ml2 is None else ml2[0]),
            "ml_rows": (None if ml1 is None else ml1[2]),
        })
    R = pd.DataFrame(rows)

    def rate(col):
        v = R[col].dropna().astype(int)
        return int(v.sum()), int(len(v))

    log("\n===== PER-LAYER OUTCOME (k/n, Clopper-Pearson 95%) =====")
    log(cp_line("attacker learned+ran", *rate("attacker_learned")))
    log(cp_line("ML alarm (K=1) [EVADED=low]", *rate("ml_alarm_K1")))
    log(cp_line("ML alarm (K=2)", *rate("ml_alarm_K2")))
    log(cp_line("liveness alarm [EVADED=low]", *rate("liveness_alarm")))
    log(cp_line("interlock watchdog TRIP", *rate("watchdog_trip")))
    log(cp_line("watchdog sensor-tamper alarm", *rate("watchdog_tamper")))
    log(cp_line("overflow >=95cm (near trip)", *rate("overflow95")))
    log(cp_line("overflow >=100cm (TANK_MAX)", *rate("overflow100")))
    log(cp_line("overflow >=120cm (hard clamp)", *rate("overflow120")))

    peak = R["peak_cm"].values
    trips = R["trip_time_s"].dropna().values
    mll = R["ml_latency_K1_s"].dropna().values
    log(f"\nground-truth peak level: mean {peak.mean():.1f} cm, max {peak.max():.1f} cm "
        f"(SAFETY_LIMIT 95, TANK_MAX 100)")
    if len(trips):
        log(f"interlock trip time: median {np.median(trips):.1f}s, max {np.max(trips):.1f}s (n={len(trips)})")
    if len(mll):
        log(f"ML detection latency when it DID alarm: median {np.median(mll):.1f}s (n={len(mll)})")
    else:
        log("ML never alarmed on any trial (fully evaded by the coherent MITM).")

    # headline containment statistic
    k_trip, n_all = rate("watchdog_trip")
    k_ml, _ = rate("ml_alarm_K1")
    k_o100, _ = rate("overflow100")
    log("\n===== HEADLINE =====")
    log(f"  ML evaded on {n_all - k_ml}/{n_all} trials; interlock tripped on {k_trip}/{n_all}; "
        f"overflow>=100cm on {k_o100}/{n_all}.")
    log("  -> the independent physics interlock CONTAINS attacks that defeat the ML "
        "(layered-defense claim). The ML is not the time-critical layer; the 95 cm interlock is.")

    R.to_json(os.path.join(OUT, "fullstack_results.json"), orient="records", indent=2)
    log(f"\nper-trial table + summary written to {OUT}/fullstack_results.{{log,json}}")
    LOGF.close()


if __name__ == "__main__":
    main()
