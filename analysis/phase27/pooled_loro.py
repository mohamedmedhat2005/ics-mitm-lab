#!/usr/bin/env python3
"""
Phase 2.7 step 7 REVIEW follow-up: POOLED LORO AUC vs MEAN-PER-FOLD AUC.

Mean per-fold AUC (what was originally reported) averages 50 small, independent AUC values --
some two-class LORO folds have very few positive or negative samples (a single short
recording's worth of windows), so their individual AUC can be a noisy 0.0/0.5/1.0 extreme that
drags the MEAN down/up without being a reliable estimate on its own. POOLED LORO AUC instead
concatenates every fold's out-of-fold (y_true, score) pairs across ALL 109 recordings (not
just the two-class ones -- a single-class fold still contributes correctly-labelled points to
the pooled ROC) into ONE large test set and computes ONE AUC on it. This is the standard fix
for exactly the "LORO looks much worse than held-out" pattern, and it directly tests whether
the gap (e.g. CNN: 0.71 mean-per-fold vs 0.95 held-out) is a real generalization problem or an
artifact of averaging many small, noisy per-fold AUCs.

Re-runs the full 109-fold LORO loop for CNN/GRU/LSTM (same seed=42, same hidden sizes as
already selected and stored, same epoch budget) AND for XGBoost (window-aligned test rows, same
deployed params, ALL 109 recordings this time -- not just the 50 two-class ones used for the
item-2 Wilcoxon comparison), capturing every out-of-fold score this time.

Run with the xgboost venv python. Outputs: figdata13/deep/review/pooled_loro.{log,json}.
"""
import os, json, importlib.util
import numpy as np
from sklearn.metrics import roc_auc_score

_here = os.path.dirname(__file__)
def _load(mod, fn):
    s = importlib.util.spec_from_file_location(mod, os.path.join(_here, fn))
    m = importlib.util.module_from_spec(s); s.loader.exec_module(m); return m
el = _load("el", "eval_light.py")
e2 = _load("e2", "eval_light2.py")
dm = _load("dm", "deep_models.py")

FEAT = dm.FEAT
W = dm.W
DEPLOY_PARAMS = {"n_estimators": 300, "max_depth": 2, "learning_rate": 0.1,
                 "subsample": 0.8, "colsample_bytree": 0.8, "min_child_weight": 1, "reg_lambda": 1.0}
OUT = "figdata13/deep/review"
os.makedirs(OUT, exist_ok=True)
LORO_EPOCHS = 8
SEED = 42
lines = []
def log(*a):
    s = " ".join(str(x) for x in a); print(s); lines.append(s)


def dl_pooled_loro(arch, hidden, Xtr_w, ytr_w, gtr_w):
    dm.SEED = SEED
    recs = sorted(set(gtr_w))
    y_pool, p_pool = [], []
    two_class_aucs = []
    n_aborted = 0
    for ri, r in enumerate(recs):
        te = gtr_w == r; tr = ~te
        det, aborted, _ = dm.fit_torch(arch, Xtr_w[tr], ytr_w[tr], hidden=hidden,
                                        epochs=LORO_EPOCHS, tag=f"pooled-{arch}-{ri+1}/{len(recs)}")
        if aborted:
            n_aborted += 1; continue
        p = det.proba(Xtr_w[te])
        yte = ytr_w[te]
        y_pool.append(yte); p_pool.append(p)
        if len(set(yte)) > 1:
            two_class_aucs.append(float(roc_auc_score(yte, p)))
    y_pool = np.concatenate(y_pool); p_pool = np.concatenate(p_pool)
    pooled_auc = float(roc_auc_score(y_pool, p_pool))
    return {"pooled_auc": pooled_auc, "pooled_n": int(len(y_pool)),
            "mean_per_fold_auc": float(np.mean(two_class_aucs)) if two_class_aucs else None,
            "sd_per_fold_auc": float(np.std(two_class_aucs)) if two_class_aucs else None,
            "n_two_class_folds": len(two_class_aucs), "n_aborted": n_aborted}


def xgb_pooled_loro(train_df):
    recs = sorted(train_df["recording"].unique())
    y_pool, p_pool = [], []
    two_class_aucs = []
    for rec in recs:
        sub = train_df[train_df["recording"] == rec].sort_values("t_rel")
        if len(sub) < W:
            continue
        test_rows = sub.iloc[W - 1:]
        ytest = test_rows["label"].values
        tr = train_df[train_df["recording"] != rec]
        m = e2.make_model("XGBoost", DEPLOY_PARAMS)
        m.fit(tr[FEAT].values, tr["label"].values)
        p = m.predict_proba(test_rows[FEAT].values)[:, 1]
        y_pool.append(ytest); p_pool.append(p)
        if len(set(ytest)) > 1:
            two_class_aucs.append(float(roc_auc_score(ytest, p)))
    y_pool = np.concatenate(y_pool); p_pool = np.concatenate(p_pool)
    pooled_auc = float(roc_auc_score(y_pool, p_pool))
    return {"pooled_auc": pooled_auc, "pooled_n": int(len(y_pool)),
            "mean_per_fold_auc": float(np.mean(two_class_aucs)) if two_class_aucs else None,
            "sd_per_fold_auc": float(np.std(two_class_aucs)) if two_class_aucs else None,
            "n_two_class_folds": len(two_class_aucs)}


def main():
    log("Phase 2.7 step 7 REVIEW: pooled LORO AUC vs mean-per-fold AUC vs held-out AUC")
    log("=" * 70)
    train = el.load_split("figdata12/train")
    Xtr_w, ytr_w, gtr_w, atr_w, _ = dm.make_windows(train, split_tag="train")

    results = {}
    for arch in ("cnn", "gru", "lstm"):
        stored = json.load(open(f"figdata13/deep/{arch}_results.json"))
        hidden = stored["selection"]["best"]["hidden"]
        log(f"\n--- {arch} (hidden={hidden}) ---")
        r = dl_pooled_loro(arch, hidden, Xtr_w, ytr_w, gtr_w)
        r["heldout_auc_stored"] = stored["heldout_auc"]
        r["mean_per_fold_auc_stored"] = stored["loro_cv"]["auc_mean"]
        results[arch] = r
        log(f"  pooled LORO AUC: {r['pooled_auc']:.4f} (n={r['pooled_n']}) | "
            f"mean-per-fold AUC (recomputed): {r['mean_per_fold_auc']:.4f}+/-{r['sd_per_fold_auc']:.4f} "
            f"(stored: {r['mean_per_fold_auc_stored']:.4f}) | held-out AUC: {r['heldout_auc_stored']:.4f}")
        gap_pooled = r["heldout_auc_stored"] - r["pooled_auc"]
        gap_mean = r["heldout_auc_stored"] - r["mean_per_fold_auc"]
        log(f"  held-out minus pooled-LORO gap: {gap_pooled:+.4f} | "
            f"held-out minus mean-per-fold-LORO gap: {gap_mean:+.4f}")

    log(f"\n--- XGBoost (window-aligned LORO, all 109 recordings) ---")
    rx = xgb_pooled_loro(train)
    results["xgboost"] = rx
    log(f"  pooled LORO AUC: {rx['pooled_auc']:.4f} (n={rx['pooled_n']}) | "
        f"mean-per-fold AUC: {rx['mean_per_fold_auc']:.4f}+/-{rx['sd_per_fold_auc']:.4f} "
        f"(n_two_class_folds={rx['n_two_class_folds']})")
    log(f"  (for reference, the ORIGINAL un-windowed row-level XGBoost LORO from "
        f"figdata12/models2/results2.json was 0.85+/-0.18 on 50/109 two-class folds)")

    json.dump(results, open(os.path.join(OUT, "pooled_loro.json"), "w"), indent=2)
    with open(os.path.join(OUT, "pooled_loro.log"), "w") as f:
        f.write("\n".join(lines) + "\n")
    log(f"\nwritten to {OUT}/pooled_loro.{{log,json}}")


if __name__ == "__main__":
    main()
