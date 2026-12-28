#!/usr/bin/env python3
"""
Phase 2.9 Experiment 16 (reviewer item 16): retrain the learned detectors WITH the off-path
reading x_r + its rate, OFFLINE, on the x_r-bearing corpus. Plus the strong CUSUM baseline, the
observer-residual negative contrast, and the untrained cross-channel rule. Pre-registered in
figdata14/PREREG_exp16.md. READ-ONLY on existing recordings; writes only figdata14/exp16/.

Does NOT touch the deployed detector (eval_light*.py / live_detectors.py / exported model),
figdata12 results, plc_server.py, docker-compose, certs/, or any tag. make_model()/GRIDS below are
copied verbatim from analysis/phase27/eval_light.py (deployed configs) so this script is fully
self-contained and the deployed file is never imported or modified.

Corpus (Option A, approved):
  adaptive attack : figdata13/n100 (multi_reg) + figdata14/n100_hb_perfect + n100_poll_sync (100 each)
  benign          : figdata13/soak (30 episodes)   out-of-sample: figdata13/live (10 ben + 5 imp)
Split: leave-one-attack-profile-out (LOPO). Calibration: threshold at 5% validation-benign FP.
"""
import os, json, glob, warnings
import numpy as np
import pandas as pd
from scipy.stats import beta

warnings.filterwarnings("ignore", category=FutureWarning)   # sklearn 1.10 'C' deprecation (benign)

SEED = 42
ONSET, GRACE = 8.0, 2.0
FP_TARGET = 0.05
RULE_TAU = 5.0

PROFILES = {"multi_reg": "figdata13/n100",
            "hb_perfect": "figdata14/n100_hb_perfect",
            "poll_sync": "figdata14/n100_poll_sync"}
SOAK_DIR = "figdata13/soak"
LIVE_DIR = "figdata13/live"
OUT = "figdata14/exp16"
os.makedirs(OUT, exist_ok=True)
LOGF = open(os.path.join(OUT, "exp16.log"), "w")

OP = ["level", "pump", "valve", "setpoint", "latch", "redundant", "dlevel", "hb_inc",
      "resid", "abs_resid", "phys_viol", "hb_frozen"]            # raw heartbeat EXCLUDED
SETS = {"O": OP, "O+R": OP + ["x_r", "dx_r"]}
MODELS = ["LogisticRegression", "RandomForest", "XGBoost"]

# ----- deployed configs, copied verbatim from analysis/phase27/eval_light.py -----
GRIDS = {
    "LogisticRegression": [{"C": c} for c in (0.1, 1.0, 10.0)],
    "RandomForest": [{"n_estimators": 200, "max_depth": None},
                     {"n_estimators": 200, "max_depth": 8},
                     {"n_estimators": 400, "max_depth": 8}],
    "XGBoost": [{"n_estimators": 200, "max_depth": 3, "learning_rate": 0.1},
                {"n_estimators": 200, "max_depth": 3, "learning_rate": 0.3},
                {"n_estimators": 200, "max_depth": 6, "learning_rate": 0.1}],
}


def make_model(name, params):
    from sklearn.ensemble import RandomForestClassifier
    from sklearn.linear_model import LogisticRegression
    from sklearn.preprocessing import StandardScaler
    from sklearn.pipeline import make_pipeline
    if name == "LogisticRegression":
        return make_pipeline(StandardScaler(),
                             LogisticRegression(max_iter=2000, class_weight="balanced",
                                                C=params["C"], random_state=SEED))
    if name == "RandomForest":
        return RandomForestClassifier(n_estimators=params["n_estimators"],
                                      max_depth=params["max_depth"],
                                      class_weight="balanced", random_state=SEED, n_jobs=2)
    from xgboost import XGBClassifier
    return XGBClassifier(n_estimators=params["n_estimators"], max_depth=params["max_depth"],
                         learning_rate=params["learning_rate"], subsample=0.9,
                         colsample_bytree=0.9, eval_metric="logloss",
                         random_state=SEED, n_jobs=2, tree_method="hist")


def log(*a):
    s = " ".join(str(x) for x in a)
    print(s); LOGF.write(s + "\n"); LOGF.flush()


def cp(k, n):
    if n == 0:
        return [None, None]
    return [0.0 if k == 0 else float(beta.ppf(.025, k, n - k + 1)),
            1.0 if k == n else float(beta.ppf(.975, k + 1, n - k))]


def thr_at_fp(benign, fp=FP_TARGET):
    """Deployed eval_light2.threshold_at_fp: (1-fp) quantile of benign scores, clipped."""
    if len(benign) == 0:
        return 0.5
    q = np.quantile(benign, 1.0 - fp)
    return float(min(max(q, 1e-6), 1 - 1e-6))


GN = ["t_rel", "x_r", "g_pump", "g_safety"]


def engineer(d):
    d = d.sort_values("t_rel").reset_index(drop=True)
    d["dlevel"] = d.level.diff().fillna(0.)
    d["hb_inc"] = d.heartbeat.diff().fillna(1.)
    d["resid"] = d.level - d.redundant
    d["abs_resid"] = d.resid.abs()
    d["phys_viol"] = ((d.pump == 1) & (d.dlevel <= 0)).astype(int)
    d["hb_frozen"] = (d.hb_inc <= 0).astype(int)
    d["dx_r"] = d.x_r.diff().fillna(0.)
    return d


def load_trial(op_path, gr_path):
    d = pd.read_csv(op_path).sort_values("t_rel")
    g = pd.read_csv(gr_path, header=None, names=GN).sort_values("t_rel")
    trip = g.loc[(g.g_safety == 1) & (g.t_rel > ONSET), "t_rel"]
    d = pd.merge_asof(d, g[["t_rel", "x_r"]], on="t_rel", direction="backward", tolerance=1.0)
    d = d.dropna(subset=["x_r", "level"]).reset_index(drop=True)
    d = engineer(d)
    return d, (float(trip.iloc[0]) if len(trip) else None)


# ---------- load corpus ----------
log("loading corpus ...")
atk = {p: {t: load_trial(f"{d}/hmiview_{t}.csv", f"{d}/ground_{t}.csv") for t in range(1, 101)}
       for p, d in PROFILES.items()}
soak = {i: load_trial(f"{SOAK_DIR}/hmiview_soak_{i}.csv", f"{SOAK_DIR}/ground_soak_{i}.csv")[0]
        for i in range(0, 30)}
live = {f"{k}_{i}": load_trial(f"{LIVE_DIR}/hmiview_{k}_{i}.csv", f"{LIVE_DIR}/ground_{k}_{i}.csv")[0]
        for k, n in (("ben", 10), ("imp", 5)) for i in range(1, n + 1)}
log(f"  profiles={list(PROFILES)} trials/profile=100  soak={len(soak)}  live={len(live)}")


def select_params(name, X, y, g):
    """GroupKFold(5), score = mean AUC (copied protocol from eval_light.select_params)."""
    from sklearn.model_selection import GroupKFold
    from sklearn.metrics import roc_auc_score
    gkf = GroupKFold(n_splits=5)
    best = None
    for params in GRIDS[name]:
        aucs = []
        for tri, vai in gkf.split(X, y, g):
            m = make_model(name, params); m.fit(X[tri], y[tri])
            aucs.append(roc_auc_score(y[vai], m.predict_proba(X[vai])[:, 1]))
        ma = float(np.mean(aucs))
        if best is None or ma > best[1]:
            best = (params, ma)
    return best[0]


def trial_alarm(score, trel, thr, trip):
    """K=1: first row with score>thr at t>=ONSET. Returns detected, latency, strict_before_trip."""
    hit = trel[(score > thr) & (trel >= ONSET)]
    if not len(hit):
        return 0, None, 0
    lat = float(hit[0] - ONSET)
    strict = int(trip is not None and hit[0] < trip)
    return 1, lat, strict


def benign_fp_pre(score, trel, thr):
    return int(((score > thr) & (trel < ONSET)).any())


def run_learned(kind, feats):
    from sklearn.metrics import roc_auc_score
    pooled = []            # (detected, latency, strict) over 300 held attack trials
    pre_fp = 0             # pre-attack-window FP over 300 held attack trials
    bt_fp_k = bt_fp_n = 0  # pure-benign-trial FP (soak-test + live), pooled across folds
    br_k = br_n = 0        # pure-benign ROW-level FP (calibration check)
    fold_aucs = []
    for held in PROFILES:
        tr = [p for p in PROFILES if p != held]
        A, Btr, Bval, groups = [], [], [], []
        for p in tr:
            for t in range(1, 101):
                d, trip = atk[p][t]
                end = trip if trip else 1e9
                a = d[(d.t_rel >= ONSET + GRACE) & (d.t_rel < end)]
                if t <= 70 and len(a):
                    A.append(a); groups += [f"{p}_{t}"] * len(a)
                (Btr if t <= 70 else Bval).append(d[d.t_rel < ONSET])
        Btr += [soak[i] for i in range(0, 10)]
        Bval += [soak[i] for i in range(10, 20)]
        A = pd.concat(A); Btr = pd.concat(Btr); Bval = pd.concat(Bval)
        Xtr = pd.concat([A, Btr])[feats].values
        ytr = np.r_[np.ones(len(A)), np.zeros(len(Btr))]
        g = np.array(groups + [f"benign_{i}" for i in range(len(Btr))])
        best = select_params(kind, Xtr, ytr, g)
        m = make_model(kind, best).fit(Xtr, ytr)
        thr = thr_at_fp(m.predict_proba(Bval[feats].values)[:, 1])
        # held-profile AUC (attack-window vs pre-onset rows) + per-trial detection
        auc_rows_X, auc_rows_y = [], []
        for t in range(1, 101):
            d, trip = atk[held][t]
            sc = m.predict_proba(d[feats].values)[:, 1]
            det, lat, strict = trial_alarm(sc, d.t_rel.values, thr, trip)
            pooled.append((det, lat, strict))
            pre_fp += benign_fp_pre(sc, d.t_rel.values, thr)
            aw = (d.t_rel >= ONSET + GRACE) & (d.t_rel < (trip if trip else 1e9))
            pw = d.t_rel < ONSET
            auc_rows_X.append(sc[aw.values]); auc_rows_y.append(np.ones(int(aw.sum())))
            auc_rows_X.append(sc[pw.values]); auc_rows_y.append(np.zeros(int(pw.sum())))
        ry = np.concatenate(auc_rows_y); rx = np.concatenate(auc_rows_X)
        if len(set(ry)) > 1:
            fold_aucs.append(float(roc_auc_score(ry, rx)))
        # pure-benign FP at this fold's threshold (trial-level any-alarm + row-level)
        for d in [soak[i] for i in range(20, 30)] + list(live.values()):
            pr = m.predict_proba(d[feats].values)[:, 1]
            bt_fp_n += 1; bt_fp_k += int((pr > thr).any())
            br_n += len(pr); br_k += int((pr > thr).sum())
    return summarize(pooled, pre_fp, bt_fp_k, bt_fp_n, fold_aucs, br_k, br_n)


def summarize(pooled, pre_fp, bt_fp_k, bt_fp_n, fold_aucs, br_k=0, br_n=0):
    n = len(pooled)
    det = sum(p[0] for p in pooled)
    strict = sum(p[2] for p in pooled)
    lats = [p[1] for p in pooled if p[0]]
    return {
        "recall_at_5fp": {"k": det, "n": n, "rate": det / n, "cp95": cp(det, n)},
        "strict_before_trip": strict,
        "lopo_auc": {"mean": float(np.mean(fold_aucs)) if fold_aucs else None,
                     "sd": float(np.std(fold_aucs)) if fold_aucs else None, "folds": fold_aucs},
        "benign_fp_pure_trials": {"k": bt_fp_k, "n": bt_fp_n,
                                  "rate": bt_fp_k / bt_fp_n if bt_fp_n else None,
                                  "cp95": cp(bt_fp_k, bt_fp_n)},
        "benign_fp_rows": {"k": br_k, "n": br_n, "rate": br_k / br_n if br_n else None},
        "benign_fp_preattack_window": {"k": pre_fp, "n": n, "rate": pre_fp / n},
        "latency_s": {"n": len(lats), "median": float(np.median(lats)) if lats else None,
                      "p95": float(np.percentile(lats, 95)) if lats else None},
    }


def run_rule():
    pooled, pre_fp, bt_k, bt_n, br_k, br_n = [], 0, 0, 0, 0, 0
    for p in PROFILES:
        for t in range(1, 101):
            d, trip = atk[p][t]
            sc = (d.x_r - d.level).values
            det, lat, strict = trial_alarm(sc, d.t_rel.values, RULE_TAU, trip)
            pooled.append((det, lat, strict))
            pre_fp += benign_fp_pre(sc, d.t_rel.values, RULE_TAU)
    for d in [soak[i] for i in range(20, 30)] + list(live.values()):
        sc = (d.x_r - d.level).values
        bt_n += 1; bt_k += int((sc > RULE_TAU).any())
        br_n += len(sc); br_k += int((sc > RULE_TAU).sum())
    return summarize(pooled, pre_fp, bt_k, bt_n, [], br_k, br_n)


def cusum_series(r, k):
    S = np.zeros(len(r)); s = 0.0
    for i in range(len(r)):
        s = max(0.0, s + (r[i] - k)); S[i] = s
    return S


def calibrate_cusum():
    """k = benign residual mean+std over soak 0-19; h = 5% benign-trial FP (per-trial max S)."""
    rall = np.concatenate([(soak[i].x_r - soak[i].level).values for i in range(0, 20)])
    k = float(np.mean(rall) + np.std(rall))
    maxS = [cusum_series((soak[i].x_r - soak[i].level).values, k).max() for i in range(0, 20)]
    h = float(np.quantile(maxS, 1.0 - FP_TARGET))
    return k, h


def run_cusum(k, h):
    pooled, pre_fp, bt_k, bt_n, br_k, br_n = [], 0, 0, 0, 0, 0
    for p in PROFILES:
        for t in range(1, 101):
            d, trip = atk[p][t]
            S = cusum_series((d.x_r - d.level).values, k)
            det, lat, strict = trial_alarm(S, d.t_rel.values, h, trip)
            pooled.append((det, lat, strict))
            pre_fp += benign_fp_pre(S, d.t_rel.values, h)
    for d in [soak[i] for i in range(20, 30)] + list(live.values()):
        S = cusum_series((d.x_r - d.level).values, k)
        bt_n += 1; bt_k += int((S > h).any())
        br_n += len(S); br_k += int((S > h).sum())
    out = summarize(pooled, pre_fp, bt_k, bt_n, [], br_k, br_n)
    out["cusum_params"] = {"k_cm": k, "h": h}
    return out


def true_valve(trel, pump, safety):
    """Deterministic reconstruction, identical to analysis/phase29/model_baseline.py."""
    v = np.zeros(len(trel), dtype=int)
    for i in range(len(trel)):
        if safety[i] >= 1:
            v[i] = 1
        elif trel[i] < ONSET:
            v[i] = 1 - int(pump[i])
        else:
            v[i] = 0
    return v


def observer_resid(x_r, pump, valve):
    n = len(x_r); r = np.full(n, np.nan)
    for t in range(1, n):
        pred = max(0, min(x_r[t - 1] + 2 * pump[t - 1] - 1 * valve[t - 1], 120))
        r[t] = x_r[t] - pred
    return r


def run_observer():
    """Off-path physics-observer residual, multi_reg only (validated forcing). AS-IS, not tuned."""
    gr = {}
    for t in range(1, 101):
        g = pd.read_csv(f"{PROFILES['multi_reg']}/ground_{t}.csv", header=None, names=GN).sort_values("t_rel")
        g["g_valve"] = true_valve(g.t_rel.values, g.g_pump.values, g.g_safety.values)
        trip = g.loc[(g.g_safety == 1) & (g.t_rel > ONSET), "t_rel"]
        gr[t] = (g, float(trip.iloc[0]) if len(trip) else None)
    # benign observer residual from soak -> 5% FP threshold on per-trial max|resid|
    bmax = []
    for i in range(0, 20):
        g = pd.read_csv(f"{SOAK_DIR}/ground_soak_{i}.csv", header=None, names=GN).sort_values("t_rel")
        gv = true_valve(g.t_rel.values, g.g_pump.values, g.g_safety.values)
        rr = np.abs(observer_resid(g.x_r.values.astype(float), g.g_pump.values, gv))
        bmax.append(np.nanmax(rr))
    tau = float(np.quantile(bmax, 1.0 - FP_TARGET))
    pooled, pre_fp, bt_k, bt_n, br_k, br_n = [], 0, 0, 0, 0, 0
    for t in range(1, 101):
        g, trip = gr[t]
        rr = np.abs(observer_resid(g.x_r.values.astype(float), g.g_pump.values, g.g_valve.values))
        sc = np.nan_to_num(rr, nan=0.0)
        det, lat, strict = trial_alarm(sc, g.t_rel.values, tau, trip)
        pooled.append((det, lat, strict))
        pre_fp += benign_fp_pre(sc, g.t_rel.values, tau)
    for i in range(20, 30):
        g = pd.read_csv(f"{SOAK_DIR}/ground_soak_{i}.csv", header=None, names=GN).sort_values("t_rel")
        gv = true_valve(g.t_rel.values, g.g_pump.values, g.g_safety.values)
        rr = np.nan_to_num(np.abs(observer_resid(g.x_r.values.astype(float), g.g_pump.values, gv)), nan=0.0)
        bt_n += 1; bt_k += int((rr > tau).any())
        br_n += len(rr); br_k += int((rr > tau).sum())
    out = summarize(pooled, pre_fp, bt_k, bt_n, [], br_k, br_n)
    out["note"] = "multi_reg only (validated true-valve reconstruction); AS-IS, not tuned"
    out["observer_tau_cm"] = tau
    return out


def _med(xs):
    return float(np.median(xs)) if len(xs) else None


def item15_cusum_drift(k, h):
    """Reviewer item 15: apply the SAME calibrated CUSUM to the Exp14 slow-drift arms and compare
    its detection timing to the fixed tau=5 rule; benign FP on the Exp14 benign_ctrl arm. Uses the
    limit-only drift arms (no cc latch, limit never trips on the suppressed x_r_eff) so the residual
    ramp is uninterrupted. Residual = ticks_<t>.csv column `residual` (= x_r_eff - x_o)."""
    arms = {"drift_0.5": "figdata14/exp14_drift_0.5_limit-only",
            "drift_1.0": "figdata14/exp14_drift_1.0_limit-only"}
    out = {"cusum_params": {"k_cm": k, "h": h}, "note": "same CUSUM as Exp16; limit-only arms"}
    for rate, arm in arms.items():
        files = sorted(glob.glob(f"{arm}/ticks_*.csv"))
        cd = rd = 0; clat, rlat = [], []
        for f in files:
            t = pd.read_csv(f).sort_values("t_rel")
            trel, res, saf = t.t_rel.values, t.residual.values.astype(float), t.reg4_safety.values
            ti = np.where((saf >= 1) & (trel > ONSET))[0]
            trip = float(trel[ti[0]]) if len(ti) else None
            d1, l1, _ = trial_alarm(res, trel, RULE_TAU, trip)
            rd += d1
            if d1: rlat.append(l1)
            S = cusum_series(res, k)
            d2, l2, _ = trial_alarm(S, trel, h, trip)
            cd += d2
            if d2: clat.append(l2)
        n = len(files)
        out[rate] = {"n": n,
                     "cusum": {"det": cd, "cp95": cp(cd, n), "lat_median": _med(clat)},
                     "fixed_rule": {"det": rd, "cp95": cp(rd, n), "lat_median": _med(rlat)}}
        log(f"  {rate}: CUSUM {cd}/{n} lat_med={_med(clat)}  |  fixed rule(>5) {rd}/{n} "
            f"lat_med={_med(rlat)}")
    # benign FP on Exp14 benign_ctrl (no attack)
    bf = sorted(glob.glob("figdata14/exp14_benign_ctrl/ticks_*.csv"))
    cfp = rfp = cfr = rfr = brn = 0
    for f in bf:
        t = pd.read_csv(f); res = t.residual.values.astype(float)
        S = cusum_series(res, k)
        cfp += int((S > h).any()); rfp += int((res > RULE_TAU).any())
        cfr += int((S > h).sum()); rfr += int((res > RULE_TAU).sum()); brn += len(res)
    out["benign_ctrl_fp"] = {"n": len(bf), "cusum_trials": cfp, "rule_trials": rfp,
                             "cusum_rows": [cfr, brn], "rule_rows": [rfr, brn]}
    log(f"  benign_ctrl FP: CUSUM {cfp}/{len(bf)} trials ({cfr}/{brn} rows) | "
        f"rule {rfp}/{len(bf)} trials ({rfr}/{brn} rows)")
    return out


def main():
    log("=" * 92)
    log("EXPERIMENT 16 -- learned detectors retrained WITH off-path x_r. LOPO, 5% val-FP.")
    log("=" * 92)
    results = {"corpus": {k: 100 for k in PROFILES}, "soak": 30, "live": 15,
               "feature_sets": SETS, "onset_s": ONSET, "grace_s": GRACE, "fp_target": FP_TARGET}
    learned = {}
    for kind in MODELS:
        learned[kind] = {}
        for s, feats in SETS.items():
            log(f"\n--- {kind}  [{s}] ({len(feats)} feats) ---")
            r = run_learned(kind, feats)
            learned[kind][s] = r
            log(f"  recall@5%FP {r['recall_at_5fp']['k']}/{r['recall_at_5fp']['n']}="
                f"{r['recall_at_5fp']['rate']:.3f} CP{[round(x,3) for x in r['recall_at_5fp']['cp95']]}"
                f" | LOPO AUC {r['lopo_auc']['mean']}"
                f" | benignFP {r['benign_fp_pure_trials']['k']}/{r['benign_fp_pure_trials']['n']}"
                f" | lat_med {r['latency_s']['median']}")
    results["learned"] = learned
    log("\n--- cross-channel rule (x_r - x_o > 5, K=1) ---")
    results["rule"] = run_rule()
    log(f"  recall {results['rule']['recall_at_5fp']['k']}/300 | benignFP "
        f"{results['rule']['benign_fp_pure_trials']['k']}/{results['rule']['benign_fp_pure_trials']['n']}"
        f" | lat_med {results['rule']['latency_s']['median']}")
    k, h = calibrate_cusum()
    log(f"\n--- CUSUM(x_r - x_o)  k={k:.3f}cm h={h:.3f} (5% benign FP) ---")
    results["cusum"] = run_cusum(k, h)
    log(f"  recall {results['cusum']['recall_at_5fp']['k']}/300 | benignFP "
        f"{results['cusum']['benign_fp_pure_trials']['k']}/{results['cusum']['benign_fp_pure_trials']['n']}"
        f" | lat_med {results['cusum']['latency_s']['median']}")
    log("\n--- observer residual (off-path physics; multi_reg; AS-IS) ---")
    results["observer"] = run_observer()
    log(f"  recall {results['observer']['recall_at_5fp']['k']}/100 | benignFP "
        f"{results['observer']['benign_fp_pure_trials']['k']}/{results['observer']['benign_fp_pure_trials']['n']}"
        f" | lat_med {results['observer']['latency_s']['median']}")
    log("\n--- ITEM 15: same CUSUM on Exp14 slow-drift arms (vs fixed tau=5 rule) ---")
    results["item15_cusum_drift"] = item15_cusum_drift(k, h)
    json.dump(results, open(os.path.join(OUT, "exp16_results.json"), "w"), indent=2)
    log(f"\nwritten to {OUT}/exp16_results.json")
    LOGF.close()


if __name__ == "__main__":
    main()
