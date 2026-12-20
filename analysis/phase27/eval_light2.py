#!/usr/bin/env python3
"""
Phase 2.7 IMPROVED light-model evaluation on the EXPANDED dataset.

Adds, relative to eval_light.py (all tuned WITHOUT touching held-out):
  * Regularized RF / XGBoost grids (depth, min_samples_leaf / min_child_weight,
    subsample, reg_lambda) + LR C sweep, selected by GroupKFold(5) AUC -> aims to
    cut LORO variance.
  * Probability calibration (Platt=sigmoid and isotonic): base model fit on CORE,
    calibrator fit on VAL, pick by VAL Brier.
  * Operating points at 1% and 5% false-positive rate, set on VALIDATION benign rows.
  * Temporal debouncing: require K consecutive anomalous samples before alarming;
    K in {1,2,3} tuned on VALIDATION (max F1). Detection-latency cost = K s at 1 Hz;
    compared to overflow margins (~8.5 / 22 / 32 s).

Reports (final numbers once on held-out): per-class P/R/F1, per-attack-type recall with
Clopper-Pearson CIs at 1% and 5% FP, WITH and WITHOUT debouncing, heartbeat ablation,
LORO AUC mean+/-sd (vs the old full-RF 0.74+/-0.20), detection latency, latency/RAM.

Run with the xgboost venv python:
  python eval_light2.py
Outputs: figdata12/models2/{eval_light2.log, results2.json}
"""
import os, sys, glob, json, time, resource, importlib.util
from collections import OrderedDict, defaultdict
import numpy as np
import pandas as pd
from scipy.stats import beta

# reuse data helpers + feature lists from eval_light.py
_spec = importlib.util.spec_from_file_location("el", os.path.join(os.path.dirname(__file__), "eval_light.py"))
el = importlib.util.module_from_spec(_spec); _spec.loader.exec_module(el)

SEED = 42
TRAIN_DIR = "figdata12/train"
HELDOUT_DIR = "figdata12/heldout"
OUTDIR = "figdata12/models2"
FEAT_FULL = el.FEAT_FULL
FEAT_NOHB = el.FEAT_NOHB
ATTACK_TYPES = el.ATTACK_TYPES
clopper_pearson = el.clopper_pearson
OLD_LORO_RF = "0.74+/-0.20"   # eval_light.py full-RF LORO AUC, for explicit comparison
OVERFLOW_MARGINS_S = {"rise_start": 8.5, "cross_100cm": 22.0, "clamp_120cm": 32.0}
FP_TARGETS = [0.01, 0.05]
K_GRID = [1, 2, 3]

LOG = None


def log(*a):
    s = " ".join(str(x) for x in a); print(s)
    if LOG: LOG.write(s + "\n"); LOG.flush()


# ---- regularized grids (modest; small dataset) ----
GRIDS = {
    "LogisticRegression": [{"C": c} for c in (0.03, 0.1, 0.3, 1.0)],
    "RandomForest": [{"n_estimators": 300, "max_depth": d, "min_samples_leaf": l}
                     for d in (4, 6, 8) for l in (5, 20)],
    "XGBoost": [{"n_estimators": 300, "max_depth": d, "learning_rate": 0.1,
                 "subsample": 0.8, "colsample_bytree": 0.8,
                 "min_child_weight": m, "reg_lambda": rl}
                for d in (2, 3) for m in (1, 5) for rl in (1.0, 5.0)],
}


def make_model(name, p):
    from sklearn.ensemble import RandomForestClassifier
    from sklearn.linear_model import LogisticRegression
    from sklearn.preprocessing import StandardScaler
    from sklearn.pipeline import make_pipeline
    if name == "LogisticRegression":
        return make_pipeline(StandardScaler(),
                             LogisticRegression(max_iter=2000, class_weight="balanced",
                                                C=p["C"], random_state=SEED))
    if name == "RandomForest":
        return RandomForestClassifier(n_estimators=p["n_estimators"], max_depth=p["max_depth"],
                                      min_samples_leaf=p["min_samples_leaf"],
                                      class_weight="balanced", random_state=SEED, n_jobs=2)
    if name == "XGBoost":
        from xgboost import XGBClassifier
        return XGBClassifier(n_estimators=p["n_estimators"], max_depth=p["max_depth"],
                             learning_rate=p["learning_rate"], subsample=p["subsample"],
                             colsample_bytree=p["colsample_bytree"],
                             min_child_weight=p["min_child_weight"], reg_lambda=p["reg_lambda"],
                             eval_metric="logloss", random_state=SEED, n_jobs=2, tree_method="hist")


def select_params(name, X, y, g):
    from sklearn.model_selection import GroupKFold
    from sklearn.metrics import roc_auc_score
    gkf = GroupKFold(n_splits=5); table = []; best = None
    for p in GRIDS[name]:
        aucs = []
        for tri, vai in gkf.split(X, y, g):
            m = make_model(name, p); m.fit(X[tri], y[tri])
            aucs.append(roc_auc_score(y[vai], m.predict_proba(X[vai])[:, 1]))
        row = {"params": p, "cv_auc_mean": float(np.mean(aucs)), "cv_auc_sd": float(np.std(aucs))}
        table.append(row)
        if best is None or row["cv_auc_mean"] > best["cv_auc_mean"]:
            best = row
    return best, table


def loro_cv(name, p, X, y, groups):
    from sklearn.metrics import roc_auc_score, f1_score
    recs = sorted(set(groups)); aucs, f1s = [], []
    for r in recs:
        te = groups == r; tr = ~te
        if len(set(y[te])) < 2:
            m = make_model(name, p); m.fit(X[tr], y[tr])
            f1s.append(f1_score(y[te], m.predict(X[te]), zero_division=0)); continue
        m = make_model(name, p); m.fit(X[tr], y[tr])
        pr = m.predict_proba(X[te])[:, 1]
        aucs.append(roc_auc_score(y[te], pr)); f1s.append(f1_score(y[te], (pr >= 0.5).astype(int), zero_division=0))
    return {"n_recordings": len(recs), "auc_n": len(aucs),
            "auc_mean": float(np.mean(aucs)) if aucs else None,
            "auc_sd": float(np.std(aucs)) if aucs else None,
            "f1_mean": float(np.mean(f1s)), "f1_sd": float(np.std(f1s))}


class Calibrated:
    """Base model (already fit) + a calibrator mapping raw proba -> calibrated proba."""
    def __init__(self, base, kind, cal):
        self.base, self.kind, self.cal = base, kind, cal

    def proba(self, X):
        p = self.base.predict_proba(X)[:, 1]
        if self.kind == "sigmoid":
            return self.cal.predict_proba(p.reshape(-1, 1))[:, 1]
        return self.cal.predict(p)       # isotonic


def calibrate(name, p, Xc, yc, Xv, yv):
    """Fit base on core, calibrate on val (sigmoid + isotonic), pick by val Brier."""
    from sklearn.linear_model import LogisticRegression
    from sklearn.isotonic import IsotonicRegression
    from sklearn.metrics import brier_score_loss
    base = make_model(name, p); base.fit(Xc, yc)
    pv = base.predict_proba(Xv)[:, 1]
    sig = LogisticRegression(max_iter=1000).fit(pv.reshape(-1, 1), yv)
    iso = IsotonicRegression(out_of_bounds="clip").fit(pv, yv)
    cals = {"sigmoid": Calibrated(base, "sigmoid", sig),
            "isotonic": Calibrated(base, "isotonic", iso)}
    briers = {k: brier_score_loss(yv, c.proba(Xv)) for k, c in cals.items()}
    best_kind = min(briers, key=briers.get)
    return cals[best_kind], best_kind, {k: float(v) for k, v in briers.items()}


def threshold_at_fp(proba_benign, fp_target):
    """Threshold so that benign FP rate == fp_target (upper quantile of benign proba)."""
    if len(proba_benign) == 0:
        return 0.5
    q = np.quantile(proba_benign, 1.0 - fp_target)
    return float(min(max(q, 1e-6), 1 - 1e-6))


def debounce(pred, recs, trel, K):
    """Alarm only after K consecutive anomalous samples within a recording (time-ordered)."""
    if K <= 1:
        return pred.copy()
    out = np.zeros_like(pred)
    order = np.lexsort((trel, recs))
    inv = np.empty_like(order); inv[order] = np.arange(len(order))
    ps = pred[order]; rs = recs[order]
    run = 0
    for i in range(len(ps)):
        if i > 0 and rs[i] != rs[i - 1]:
            run = 0
        run = run + 1 if ps[i] == 1 else 0
        out[order[i]] = 1 if run >= K else 0
    return out


def tune_K(cal, Xv, yv, recs_v, trel_v, thr):
    """Pick K in K_GRID maximising val F1 at this operating threshold."""
    from sklearn.metrics import f1_score
    pv = (cal.proba(Xv) >= thr).astype(int)
    best_K, best_f1 = 1, -1.0
    for K in K_GRID:
        d = debounce(pv, recs_v, trel_v, K)
        f = f1_score(yv, d, zero_division=0)
        if f > best_f1:
            best_f1, best_K = f, K
    return best_K, float(best_f1)


def per_type_recall(pred, yho, atypes):
    out = OrderedDict()
    atk = yho == 1
    for at in ATTACK_TYPES:
        sel = (atypes == at) & atk
        n = int(sel.sum()); k = int(pred[sel].sum())
        out[at] = {"k": k, "n": n, "recall": (k / n) if n else None, "ci95": clopper_pearson(k, n)}
    return out


def detection_latency(pred, yho, recs, trel, atypes):
    """Per attack recording: onset (first label-1 t_rel) -> first alarm t_rel.
    Returns (per_type, overall)."""
    lat_by_type = defaultdict(list); missed = defaultdict(int); pooled = []
    for r in sorted(set(recs[yho == 1])):
        m = recs == r
        at = atypes[m][0]
        tr = trel[m]; lab = yho[m]; pr = pred[m]
        o = np.argsort(tr)
        tr = tr[o]; lab = lab[o]; pr = pr[o]
        onset_t = tr[np.argmax(lab == 1)]
        fired = np.where((pr == 1) & (tr >= onset_t))[0]
        if len(fired):
            lat_by_type[at].append(float(tr[fired[0]] - onset_t)); pooled.append(float(tr[fired[0]] - onset_t))
        else:
            missed[at] += 1
    per_type = {}
    for at in ATTACK_TYPES:
        v = lat_by_type[at]
        per_type[at] = {"n_detected": len(v), "n_missed": missed[at],
                        "latency_s_median": float(np.median(v)) if v else None,
                        "latency_s_max": float(np.max(v)) if v else None}
    overall = {"n_detected": len(pooled), "n_missed": int(sum(missed.values())),
               "latency_s_median": float(np.median(pooled)) if pooled else None,
               "latency_s_max": float(np.max(pooled)) if pooled else None}
    return per_type, overall


def measure_latency(cal, Xho):
    n = min(200, len(Xho)); rng = np.random.default_rng(SEED)
    samp = rng.choice(np.arange(len(Xho)), size=n, replace=len(Xho) < n)
    lat = []
    for i in samp:
        t0 = time.perf_counter(); cal.proba(Xho[i:i + 1]); lat.append((time.perf_counter() - t0) * 1000)
    lat = np.sort(np.array(lat))
    thr = []
    for _ in range(5):
        t0 = time.perf_counter(); cal.proba(Xho); thr.append(len(Xho) / (time.perf_counter() - t0))
    return {"single_row_ms_p50": float(np.percentile(lat, 50)),
            "single_row_ms_p95": float(np.percentile(lat, 95)),
            "single_row_ms_p99": float(np.percentile(lat, 99)),
            "batch_rows_per_s_mean": float(np.mean(thr))}


def _ci(t): return f"[{t[0]:.3f},{t[1]:.3f}]"


def run_ablation(tag, feats, train_df, ho_df, results):
    from sklearn.metrics import precision_recall_fscore_support, roc_auc_score
    log(f"\n########## ABLATION {tag} ({len(feats)} feats) ##########")
    X = train_df[feats].values; y = train_df["label"].values; g = train_df["recording"].values
    core_m, val_m, val_recs = el.stratified_core_val(train_df, feats)
    Xc, yc = X[core_m], y[core_m]
    Xv, yv = X[val_m], y[val_m]
    recs_v = train_df["recording"].values[val_m]; trel_v = train_df["t_rel"].values[val_m]
    Xho = ho_df[feats].values; yho = ho_df["label"].values
    recs_ho = ho_df["recording"].values; trel_ho = ho_df["t_rel"].values; at_ho = ho_df["atype"].values
    ab = {}
    for name in ("LogisticRegression", "RandomForest", "XGBoost"):
        log(f"\n  --- {name} ---")
        best, grid = select_params(name, X, y, g)
        log(f"    best params: {best['params']}  cv_auc={best['cv_auc_mean']:.4f}+/-{best['cv_auc_sd']:.4f}")
        loro = loro_cv(name, best["params"], X, y, g)
        log(f"    LORO AUC {loro['auc_mean']:.4f}+/-{loro['auc_sd']:.4f} "
            f"(n={loro['auc_n']}) | OLD full-RF was {OLD_LORO_RF}")
        cal, kind, briers = calibrate(name, best["params"], Xc, yc, Xv, yv)
        log(f"    calibration: {kind} (val Brier {briers})")
        # final calibrated probabilities on held-out (compute once)
        p_ho = cal.proba(Xho)
        auc_ho = float(roc_auc_score(yho, p_ho)) if len(set(yho)) > 1 else None
        pv_benign = cal.proba(Xv)[yv == 0]
        ops = {}
        for fp in FP_TARGETS:
            thr = threshold_at_fp(pv_benign, fp)
            Ktuned, valf1 = tune_K(cal, Xv, yv, recs_v, trel_v, thr)
            pred_raw = (p_ho >= thr).astype(int)
            # full K sweep so the FP reduction and the detection-latency cost are both visible
            ksweep = {}
            for Kuse in K_GRID:
                pred = debounce(pred_raw, recs_ho, trel_ho, Kuse)
                P, R, F, S = precision_recall_fscore_support(yho, pred, labels=[0, 1], zero_division=0)
                atk = yho == 1; ben = yho == 0
                k_atk = int(pred[atk].sum()); n_atk = int(atk.sum())
                pt, overall = detection_latency(pred, yho, recs_ho, trel_ho, at_ho)
                ksweep[f"K{Kuse}"] = {
                    "K": Kuse, "detection_latency_added_s": Kuse - 1,
                    "per_class": {"benign": {"precision": float(P[0]), "recall": float(R[0]), "f1": float(F[0]), "support": int(S[0])},
                                  "attack": {"precision": float(P[1]), "recall": float(R[1]), "f1": float(F[1]), "support": int(S[1])}},
                    "attack_recall": {"k": k_atk, "n": n_atk, "rate": k_atk / n_atk if n_atk else None,
                                      "ci95": clopper_pearson(k_atk, n_atk)},
                    "heldout_fp_rate": float(pred[ben].mean()),
                    "per_attack_type_recall": per_type_recall(pred, yho, at_ho),
                    "detection_latency_overall": overall,
                    "detection_latency_by_type": pt,
                }
            ops[f"fp{int(fp*100)}"] = {"threshold": thr, "tuned_K": Ktuned, "val_f1": valf1, "k_sweep": ksweep}
            log(f"    [FP target {int(fp*100)}%] thr={thr:.3f}  tuned K*={Ktuned} (val F1 {valf1:.3f})")
            for Kuse in K_GRID:
                d = ksweep[f"K{Kuse}"]; ov = d["detection_latency_overall"]
                latm = f"{ov['latency_s_median']:.1f}" if ov['latency_s_median'] is not None else "NA"
                latx = f"{ov['latency_s_max']:.1f}" if ov['latency_s_max'] is not None else "NA"
                log(f"      K={Kuse}(+{Kuse-1}s): atk-rec {d['attack_recall']['rate']:.3f} "
                    f"CI{_ci(d['attack_recall']['ci95'])} | heldout FP {d['heldout_fp_rate']:.3f} | "
                    f"det-lat med/max {latm}/{latx}s (missed {ov['n_missed']})")
            db = ksweep[f"K{Ktuned}"]
            log(f"      per-type recall @ tuned K={Ktuned}:")
            for at, d in db["per_attack_type_recall"].items():
                r = f"{d['recall']:.3f}" if d['recall'] is not None else "NA"
                log(f"        {at:12} {d['k']:>3}/{d['n']:<3}={r} CI{_ci(d['ci95'])}")
        lat = measure_latency(cal, Xho)
        log(f"    latency p50/p95 ms {lat['single_row_ms_p50']:.4f}/{lat['single_row_ms_p95']:.4f} "
            f"| {lat['batch_rows_per_s_mean']:.0f} rows/s | heldout AUC {auc_ho}")
        ab[name] = {"selection": {"best": best, "grid": grid}, "loro_cv": loro,
                    "calibration": {"kind": kind, "val_brier": briers},
                    "heldout_auc": auc_ho, "operating_points": ops, "latency": lat}
    results[tag] = {"features": feats, "val_recordings": val_recs, "models": ab}


def main():
    global LOG
    os.makedirs(OUTDIR, exist_ok=True)
    LOG = open(os.path.join(OUTDIR, "eval_light2.log"), "w")
    np.random.seed(SEED)
    log(f"Phase 2.7 IMPROVED light-model eval | seed {SEED} | {time.strftime('%Y-%m-%d %H:%M:%S')}")
    log(f"overflow margins (s): {OVERFLOW_MARGINS_S} | FP targets {FP_TARGETS} | K grid {K_GRID}")
    train_df = el.load_split(TRAIN_DIR); ho_df = el.load_split(HELDOUT_DIR)
    log(f"TRAIN {len(train_df)} rows / {train_df['recording'].nunique()} recs | "
        f"HELD-OUT {len(ho_df)} rows / {ho_df['recording'].nunique()} recs")
    log(f"TRAIN label counts {dict(zip(*np.unique(train_df['label'], return_counts=True)))} | "
        f"benign conditions {sorted(set(train_df[train_df['label']==0]['atype']))}")
    results = {"seed": SEED, "fp_targets": FP_TARGETS, "k_grid": K_GRID,
               "overflow_margins_s": OVERFLOW_MARGINS_S, "old_full_rf_loro": OLD_LORO_RF,
               "train_rows": int(len(train_df)), "heldout_rows": int(len(ho_df)),
               "train_recs": int(train_df['recording'].nunique()),
               "heldout_recs": int(ho_df['recording'].nunique())}
    run_ablation("full", FEAT_FULL, train_df, ho_df, results)
    run_ablation("no_heartbeat", FEAT_NOHB, train_df, ho_df, results)
    results["peak_rss_mb"] = round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0, 1)
    log(f"\npeak RSS {results['peak_rss_mb']} MB")
    with open(os.path.join(OUTDIR, "results2.json"), "w") as fh:
        json.dump(results, fh, indent=2)
    log(f"\nwritten to {OUTDIR}/")
    LOG.close()


if __name__ == "__main__":
    main()
