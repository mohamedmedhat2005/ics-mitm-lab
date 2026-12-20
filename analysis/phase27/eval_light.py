#!/usr/bin/env python3
"""
Phase 2.7 light-model evaluation (LR / RandomForest / XGBoost) on the collected
ICS telemetry dataset, with a strict no-leakage protocol:

  * Model selection  : small grid, GroupKFold(5) over TRAIN recordings, score = mean AUC
                       (threshold-independent) -> best hyperparameters. Train folds only.
  * LORO cross-val   : best params, strict leave-one-recording-out over TRAIN
                       -> per-fold AUC (+ F1 at 0.5). Cross-val headline.
  * Threshold        : split TRAIN into core/val by recording (stratified by type);
                       fit best params on core; pick threshold maximising F1 on VAL.
  * Final (held-out) : refit best params on ALL TRAIN, apply VAL threshold, evaluate
                       ONCE on the held-out recordings. Per-class P/R/F1, per-attack-type
                       recall with Clopper-Pearson CIs, confusion, AUC.
  * Ablation         : whole pipeline run twice -- full 13 features vs no-heartbeat
                       (drop heartbeat, hb_inc, hb_frozen -> 10 features).
  * Latency / RAM    : per-sample inference latency + throughput, peak RSS.

Every number is written to figdata12/models/eval_light.log and results.json.
Run with the xgboost venv python. Usage:
  python eval_light.py
"""
import os, sys, glob, json, time, resource
from collections import OrderedDict, defaultdict
import numpy as np
import pandas as pd
from scipy.stats import beta

SEED = 42
TRAIN_DIR = "figdata12/train"
HELDOUT_DIR = "figdata12/heldout"
OUTDIR = "figdata12/models"

RAW = ["level", "pump", "valve", "setpoint", "latch", "heartbeat", "redundant"]
FEAT_FULL = ["level", "pump", "valve", "setpoint", "latch", "heartbeat", "redundant",
             "dlevel", "hb_inc", "resid", "abs_resid", "phys_viol", "hb_frozen"]
HB_FEATS = ["heartbeat", "hb_inc", "hb_frozen"]          # dropped in the ablation
FEAT_NOHB = [f for f in FEAT_FULL if f not in HB_FEATS]

ATTACK_TYPES = ["low_slow", "noise_match", "poll_sync", "multi_reg", "hb_perfect"]

LOG = open(os.path.join(OUTDIR, "eval_light.log"), "w") if False else None  # set in main


def log(*a):
    s = " ".join(str(x) for x in a)
    print(s)
    if LOG:
        LOG.write(s + "\n"); LOG.flush()


def clopper_pearson(k, n, alpha=0.05):
    """Exact binomial CI. Returns (lo, hi)."""
    if n == 0:
        return (float("nan"), float("nan"))
    lo = 0.0 if k == 0 else beta.ppf(alpha / 2, k, n - k + 1)
    hi = 1.0 if k == n else beta.ppf(1 - alpha / 2, k + 1, n - k)
    return (float(lo), float(hi))


def engineer(df):
    df = df.sort_values(["recording", "t_rel"]).copy()
    for c in RAW:
        df[c] = pd.to_numeric(df[c], errors="coerce")
    df = df.dropna(subset=RAW).reset_index(drop=True)
    g = df.groupby("recording")
    df["dlevel"] = g["level"].diff().fillna(0.0)
    df["hb_inc"] = g["heartbeat"].diff().fillna(1.0)
    df["resid"] = df["level"] - df["redundant"]
    df["abs_resid"] = df["resid"].abs()
    df["phys_viol"] = ((df["pump"] == 1) & (df["dlevel"] <= 0.0)).astype(int)
    df["hb_frozen"] = (df["hb_inc"] <= 0).astype(int)
    return df


def parse_name(fname):
    stem = os.path.basename(fname)[:-4]
    parts = stem.split("_")
    kind = parts[0]                      # benign | attack
    atype = "_".join(parts[1:-1])        # e.g. low_slow ; for benign: baseline etc.
    return stem, kind, atype


def load_split(d):
    frames = []
    for f in sorted(glob.glob(os.path.join(d, "*.csv"))):
        rec, kind, atype = parse_name(f)
        sub = pd.read_csv(f)
        if sub.empty:
            continue
        sub["recording"] = rec
        sub["kind"] = kind
        sub["atype"] = atype
        frames.append(sub)
    df = pd.concat(frames, ignore_index=True)
    df = engineer(df)
    df["label"] = df["label"].astype(int)
    return df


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
    if name == "XGBoost":
        from xgboost import XGBClassifier
        return XGBClassifier(n_estimators=params["n_estimators"], max_depth=params["max_depth"],
                             learning_rate=params["learning_rate"], subsample=0.9,
                             colsample_bytree=0.9, eval_metric="logloss",
                             random_state=SEED, n_jobs=2, tree_method="hist")


# modest grids (small dataset -> keep search narrow to avoid overfitting the val split)
GRIDS = {
    "LogisticRegression": [{"C": c} for c in (0.1, 1.0, 10.0)],
    "RandomForest": [{"n_estimators": 200, "max_depth": None},
                     {"n_estimators": 200, "max_depth": 8},
                     {"n_estimators": 400, "max_depth": 8}],
    "XGBoost": [{"n_estimators": 200, "max_depth": 3, "learning_rate": 0.1},
                {"n_estimators": 200, "max_depth": 3, "learning_rate": 0.3},
                {"n_estimators": 200, "max_depth": 6, "learning_rate": 0.1}],
}


def select_params(name, Xtr, ytr, gtr):
    """GroupKFold(5) over train; score = mean AUC. Returns best params + per-grid table."""
    from sklearn.model_selection import GroupKFold
    from sklearn.metrics import roc_auc_score
    gkf = GroupKFold(n_splits=5)
    table = []
    best = None
    for params in GRIDS[name]:
        aucs = []
        for tri, vai in gkf.split(Xtr, ytr, gtr):
            m = make_model(name, params)
            m.fit(Xtr[tri], ytr[tri])
            p = m.predict_proba(Xtr[vai])[:, 1]
            aucs.append(roc_auc_score(ytr[vai], p))
        mean_auc = float(np.mean(aucs))
        table.append({"params": params, "cv_auc_mean": mean_auc, "cv_auc_sd": float(np.std(aucs))})
        if best is None or mean_auc > best["cv_auc_mean"]:
            best = table[-1]
    return best, table


def loro_cv(name, params, X, y, groups):
    """Strict leave-one-recording-out. Per-fold AUC + F1@0.5."""
    from sklearn.metrics import roc_auc_score, f1_score
    recs = sorted(set(groups))
    aucs, f1s = [], []
    for r in recs:
        te = groups == r
        tr = ~te
        yte = y[te]
        if len(set(yte)) < 2:
            # single-class held-out recording: AUC undefined, still score F1
            m = make_model(name, params); m.fit(X[tr], y[tr])
            pred = m.predict(X[te])
            f1s.append(f1_score(yte, pred, zero_division=0))
            continue
        m = make_model(name, params); m.fit(X[tr], y[tr])
        proba = m.predict_proba(X[te])[:, 1]
        pred = (proba >= 0.5).astype(int)
        aucs.append(roc_auc_score(yte, proba))
        f1s.append(f1_score(yte, pred, zero_division=0))
    return {"n_recordings": len(recs),
            "auc_mean": float(np.mean(aucs)) if aucs else None,
            "auc_sd": float(np.std(aucs)) if aucs else None,
            "auc_n": len(aucs),
            "f1_mean": float(np.mean(f1s)), "f1_sd": float(np.std(f1s))}


def pick_threshold(name, params, Xc, yc, Xv, yv):
    """Fit on core, choose threshold maximising F1 on validation."""
    from sklearn.metrics import f1_score
    m = make_model(name, params); m.fit(Xc, yc)
    pv = m.predict_proba(Xv)[:, 1]
    ths = np.unique(np.round(pv, 3))
    ths = np.clip(np.concatenate([[0.01], ths, [0.99]]), 0.01, 0.99)
    best_t, best_f1 = 0.5, -1.0
    for t in ths:
        f = f1_score(yv, (pv >= t).astype(int), zero_division=0)
        if f > best_f1:
            best_f1, best_t = f, float(t)
    return best_t, float(best_f1)


def stratified_core_val(train_df, feats, val_frac=0.3):
    """Split TRAIN recordings into core/val, stratified by (kind,atype)."""
    rng = np.random.default_rng(SEED)
    rec_type = train_df.groupby("recording")[["kind", "atype"]].first()
    by_t = defaultdict(list)
    for rec, row in rec_type.iterrows():
        by_t[(row["kind"], row["atype"])].append(rec)
    val = set()
    for t, recs in by_t.items():
        recs = sorted(recs); rng.shuffle(recs)
        k = max(1, round(len(recs) * val_frac)) if len(recs) >= 2 else 0
        val.update(recs[:k])
    is_val = train_df["recording"].isin(val).values
    return ~is_val, is_val, sorted(val)


def eval_heldout(name, params, threshold, Xtr, ytr, Xho, yho, ho_df):
    """Refit on ALL train, apply threshold, full held-out metrics."""
    from sklearn.metrics import (precision_recall_fscore_support, confusion_matrix,
                                  roc_auc_score)
    m = make_model(name, params); m.fit(Xtr, ytr)
    proba = m.predict_proba(Xho)[:, 1]
    pred = (proba >= threshold).astype(int)

    # per-class P/R/F1
    P, R, F, S = precision_recall_fscore_support(yho, pred, labels=[0, 1], zero_division=0)
    per_class = {
        "benign": {"precision": float(P[0]), "recall": float(R[0]), "f1": float(F[0]), "support": int(S[0])},
        "attack": {"precision": float(P[1]), "recall": float(R[1]), "f1": float(F[1]), "support": int(S[1])},
    }
    cm = confusion_matrix(yho, pred, labels=[0, 1]).tolist()
    auc = float(roc_auc_score(yho, proba)) if len(set(yho)) > 1 else None

    # aggregate attack recall + CP, benign specificity + CP
    atk_mask = yho == 1
    k_atk = int(pred[atk_mask].sum()); n_atk = int(atk_mask.sum())
    ben_mask = yho == 0
    k_ben = int((pred[ben_mask] == 0).sum()); n_ben = int(ben_mask.sum())
    agg = {
        "attack_recall": {"k": k_atk, "n": n_atk, "rate": k_atk / n_atk if n_atk else None,
                          "ci95": clopper_pearson(k_atk, n_atk)},
        "benign_specificity": {"k": k_ben, "n": n_ben, "rate": k_ben / n_ben if n_ben else None,
                               "ci95": clopper_pearson(k_ben, n_ben)},
    }

    # per-attack-type recall (only attack rows of that type) + CP CI
    per_type = OrderedDict()
    atypes = ho_df["atype"].values
    for at in ATTACK_TYPES:
        sel = (atypes == at) & atk_mask
        n = int(sel.sum()); k = int(pred[sel].sum())
        per_type[at] = {"k": k, "n": n, "recall": (k / n) if n else None,
                        "ci95": clopper_pearson(k, n)}
    return {"params": params, "threshold": threshold, "auc": auc,
            "per_class": per_class, "confusion_rows_true_cols_pred": cm,
            "aggregate": agg, "per_attack_type_recall": per_type}, m


def measure_latency(model, Xho):
    """Single-row inference latency (n=200) + batch throughput."""
    n = min(200, len(Xho))
    idx = np.arange(len(Xho))
    rng = np.random.default_rng(SEED)
    samp = rng.choice(idx, size=n, replace=len(Xho) < n)
    lat = []
    for i in samp:
        row = Xho[i:i + 1]
        t0 = time.perf_counter()
        model.predict(row)
        lat.append((time.perf_counter() - t0) * 1000.0)  # ms
    lat = np.array(sorted(lat))
    # throughput: predict the whole held-out set, 5 reps
    thr = []
    for _ in range(5):
        t0 = time.perf_counter()
        model.predict(Xho)
        dt = time.perf_counter() - t0
        thr.append(len(Xho) / dt)
    return {"single_row_ms_p50": float(np.percentile(lat, 50)),
            "single_row_ms_p95": float(np.percentile(lat, 95)),
            "single_row_ms_p99": float(np.percentile(lat, 99)),
            "single_row_n": n,
            "batch_throughput_rows_per_s_mean": float(np.mean(thr)),
            "batch_throughput_rows_per_s_sd": float(np.std(thr))}


def run_ablation(tag, feats, train_df, ho_df, results):
    log(f"\n########## ABLATION: {tag}  ({len(feats)} features) ##########")
    Xtr_all = train_df[feats].values; ytr_all = train_df["label"].values
    gtr_all = train_df["recording"].values
    Xho = ho_df[feats].values; yho = ho_df["label"].values

    core_mask, val_mask, val_recs = stratified_core_val(train_df, feats)
    log(f"  core/val split: core rows {int(core_mask.sum())}, val rows {int(val_mask.sum())}, "
        f"val recordings {len(val_recs)}")

    ab = {}
    for name in ("LogisticRegression", "RandomForest", "XGBoost"):
        log(f"\n  --- {name} ---")
        best, grid_table = select_params(name, Xtr_all, ytr_all, gtr_all)
        log(f"    best params (by GroupKFold-5 mean AUC): {best['params']}  "
            f"cv_auc={best['cv_auc_mean']:.4f}+/-{best['cv_auc_sd']:.4f}")
        loro = loro_cv(name, best["params"], Xtr_all, ytr_all, gtr_all)
        log(f"    LORO ({loro['auc_n']} 2-class recs): AUC {loro['auc_mean']:.4f}"
            f"+/-{loro['auc_sd']:.4f} | F1@0.5 {loro['f1_mean']:.4f}+/-{loro['f1_sd']:.4f}")
        thr, valf1 = pick_threshold(name, best["params"],
                                    Xtr_all[core_mask], ytr_all[core_mask],
                                    Xtr_all[val_mask], ytr_all[val_mask])
        log(f"    threshold (max-F1 on val): {thr:.3f} (val F1 {valf1:.3f})")
        ho, fitted = eval_heldout(name, best["params"], thr,
                                  Xtr_all, ytr_all, Xho, yho, ho_df)
        pc = ho["per_class"]
        log(f"    HELD-OUT per-class: benign P/R/F1 "
            f"{pc['benign']['precision']:.3f}/{pc['benign']['recall']:.3f}/{pc['benign']['f1']:.3f}"
            f" | attack {pc['attack']['precision']:.3f}/{pc['attack']['recall']:.3f}/{pc['attack']['f1']:.3f}"
            f" | AUC {ho['auc']:.4f}")
        ag = ho["aggregate"]
        log(f"    HELD-OUT attack recall {ag['attack_recall']['k']}/{ag['attack_recall']['n']}="
            f"{ag['attack_recall']['rate']:.3f} CI{_ci(ag['attack_recall']['ci95'])} | "
            f"benign spec {ag['benign_specificity']['k']}/{ag['benign_specificity']['n']}="
            f"{ag['benign_specificity']['rate']:.3f} CI{_ci(ag['benign_specificity']['ci95'])}")
        log(f"    HELD-OUT per-attack-type recall (k/n, CI95):")
        for at, d in ho["per_attack_type_recall"].items():
            r = f"{d['recall']:.3f}" if d["recall"] is not None else "NA"
            log(f"       {at:12} {d['k']:>3}/{d['n']:<3} = {r}  CI{_ci(d['ci95'])}")
        lat = measure_latency(fitted, Xho)
        log(f"    latency single-row p50/p95/p99 ms: "
            f"{lat['single_row_ms_p50']:.4f}/{lat['single_row_ms_p95']:.4f}/{lat['single_row_ms_p99']:.4f}"
            f" | throughput {lat['batch_throughput_rows_per_s_mean']:.0f}"
            f"+/-{lat['batch_throughput_rows_per_s_sd']:.0f} rows/s")
        ab[name] = {"selection": {"best": best, "grid": grid_table},
                    "loro_cv": loro, "threshold": thr, "val_f1": valf1,
                    "heldout": ho, "latency": lat}
    results[tag] = {"features": feats, "val_recordings": val_recs, "models": ab}


def _ci(t):
    return f"[{t[0]:.3f},{t[1]:.3f}]"


def main():
    global LOG
    os.makedirs(OUTDIR, exist_ok=True)
    LOG = open(os.path.join(OUTDIR, "eval_light.log"), "w")
    np.random.seed(SEED)
    log(f"Phase 2.7 light-model eval | seed {SEED} | {time.strftime('%Y-%m-%d %H:%M:%S')}")

    train_df = load_split(TRAIN_DIR)
    ho_df = load_split(HELDOUT_DIR)
    log(f"TRAIN: {len(train_df)} rows, {train_df['recording'].nunique()} recordings, "
        f"labels {dict(zip(*np.unique(train_df['label'], return_counts=True)))}")
    log(f"HELD-OUT: {len(ho_df)} rows, {ho_df['recording'].nunique()} recordings, "
        f"labels {dict(zip(*np.unique(ho_df['label'], return_counts=True)))}")

    results = {"seed": SEED, "features_full": FEAT_FULL, "features_nohb": FEAT_NOHB,
               "attack_types": ATTACK_TYPES,
               "train_rows": int(len(train_df)), "heldout_rows": int(len(ho_df))}

    run_ablation("full", FEAT_FULL, train_df, ho_df, results)
    run_ablation("no_heartbeat", FEAT_NOHB, train_df, ho_df, results)

    peak_rss_mb = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0
    results["peak_rss_mb"] = round(peak_rss_mb, 1)
    log(f"\npeak RSS this process: {peak_rss_mb:.1f} MB")

    with open(os.path.join(OUTDIR, "results.json"), "w") as fh:
        json.dump(results, fh, indent=2)
    log(f"\nresults.json + eval_light.log written to {OUTDIR}/")
    LOG.close()


if __name__ == "__main__":
    main()
