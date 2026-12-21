#!/usr/bin/env python3
"""
Phase 2.7 step 7 REVIEW item 2: fair LORO comparison, XGBoost vs each deep model, on the
EXACT SAME 50 two-class recording folds, with a paired Wilcoxon signed-rank test.

For each of the 50 recordings that have per_fold_auc in the deep models' results (i.e. the
windowed labels for that recording contain both classes), XGBoost is retrained on ALL OTHER
recordings' FULL rows (FEAT_FULL, best deployed params) and scored on that recording's
WINDOW-ALIGNED rows only (the last n-W+1 rows in time order, i.e. the same rows whose labels
the windowed deep models were scored on for that fold) -- so both sides of each pair are
evaluated on the IDENTICAL set of ground-truth labels.

Run with the xgboost venv python (after the CORRECTED deep_models.py seed-42 runs have been
re-generated with per_fold_auc). Outputs: figdata13/deep/review/fair_loro_compare.{log,json}.
"""
import os, sys, json, importlib.util
import numpy as np
from scipy.stats import wilcoxon

SEED = 42


def bootstrap_median_diff_ci(a, b, n_boot=10000, seed=SEED):
    """Bootstrap 95% CI for the median of the paired difference (a - b), resampling pairs."""
    rng = np.random.default_rng(seed)
    a = np.asarray(a); b = np.asarray(b)
    diff = a - b
    n = len(diff)
    boot_medians = np.empty(n_boot)
    for i in range(n_boot):
        idx = rng.integers(0, n, n)
        boot_medians[i] = np.median(diff[idx])
    lo, hi = np.percentile(boot_medians, [2.5, 97.5])
    return {"median_diff": float(np.median(diff)), "ci95": [float(lo), float(hi)]}


def holm_correction(pvals):
    """Holm-Bonferroni step-down correction. pvals: dict name->p. Returns dict name->p_adj."""
    items = sorted(pvals.items(), key=lambda kv: kv[1])
    m = len(items)
    adj = {}
    running_max = 0.0
    for i, (name, p) in enumerate(items):
        val = min((m - i) * p, 1.0)
        running_max = max(running_max, val)
        adj[name] = running_max
    return adj

_here = os.path.dirname(__file__)
def _load(mod, fn):
    s = importlib.util.spec_from_file_location(mod, os.path.join(_here, fn))
    m = importlib.util.module_from_spec(s); s.loader.exec_module(m); return m
el = _load("el", "eval_light.py")
e2 = _load("e2", "eval_light2.py")
dm = _load("dm", "deep_models.py")

FEAT = el.FEAT_FULL
W = dm.W
DEPLOY_PARAMS = {"n_estimators": 300, "max_depth": 2, "learning_rate": 0.1,
                 "subsample": 0.8, "colsample_bytree": 0.8, "min_child_weight": 1, "reg_lambda": 1.0}
OUT = "figdata13/deep/review"
os.makedirs(OUT, exist_ok=True)
lines = []
def log(*a):
    s = " ".join(str(x) for x in a); print(s); lines.append(s)


def xgb_loro_matched(train_df, recording_ids):
    """XGBoost LORO AUC on exactly `recording_ids`, test set = window-aligned rows only
    (drop first W-1 rows of the held-out recording) so the label set matches the DL fold."""
    from sklearn.metrics import roc_auc_score
    per_fold = {}
    for rec in recording_ids:
        sub = train_df[train_df["recording"] == rec].sort_values("t_rel")
        if len(sub) < W:
            continue
        test_rows = sub.iloc[W - 1:]           # window-aligned labels, matches DL's window set
        ytest = test_rows["label"].values
        if len(set(ytest)) < 2:
            continue
        tr = train_df[train_df["recording"] != rec]
        m = e2.make_model("XGBoost", DEPLOY_PARAMS)
        m.fit(tr[FEAT].values, tr["label"].values)
        p = m.predict_proba(test_rows[FEAT].values)[:, 1]
        per_fold[rec] = float(roc_auc_score(ytest, p))
    return per_fold


def main():
    log("Phase 2.7 step 7 REVIEW item 2: fair LORO comparison (matched 50 folds)")
    log("=" * 70)
    train_df = el.load_split("figdata12/train")

    dl_folds = {}
    for arch in ("cnn", "gru", "lstm"):
        d = json.load(open(f"figdata13/deep/{arch}_results.json"))
        pf = d["loro_cv"].get("per_fold_auc")
        if not pf:
            log(f"ERROR: {arch}_results.json has no per_fold_auc -- re-run deep_models.py "
                f"(corrected version) for this arch first.")
            return
        dl_folds[arch] = pf

    # recording-id sets should be identical across archs (same windowing, same train set)
    rec_sets = {arch: set(pf.keys()) for arch, pf in dl_folds.items()}
    common = set.intersection(*rec_sets.values())
    log(f"two-class fold recording-id sets: cnn={len(rec_sets['cnn'])} gru={len(rec_sets['gru'])} "
        f"lstm={len(rec_sets['lstm'])} | common to all three: {len(common)}")
    if len(set.union(*rec_sets.values()) - common):
        log(f"  NOTE: {len(set.union(*rec_sets.values()) - common)} recordings differ between "
            f"archs' two-class fold sets (expected if window-label class balance for a "
            f"borderline recording is sensitive to it, harmless -- using the INTERSECTION "
            f"for the fairest apples-to-apples comparison)")
    recs = sorted(common)
    log(f"using {len(recs)} recordings common to all three deep models' LORO folds\n")

    log("retraining XGBoost LORO matched to these recordings (window-aligned test rows)...")
    xgb_folds = xgb_loro_matched(train_df, recs)
    log(f"XGBoost matched-fold AUC computed for {len(xgb_folds)}/{len(recs)} recordings")

    # keep only recordings where ALL FOUR models have a value
    final_recs = [r for r in recs if r in xgb_folds]
    results = {"n_folds": len(final_recs), "recordings": final_recs}

    def stats(vals):
        a = np.array(vals)
        return {"median": float(np.median(a)), "iqr": [float(np.percentile(a, 25)),
                float(np.percentile(a, 75))], "mean": float(np.mean(a)), "sd": float(np.std(a))}

    xgb_vals = [xgb_folds[r] for r in final_recs]
    results["xgboost"] = stats(xgb_vals)
    log(f"\nXGBoost (matched, n={len(final_recs)}): median={results['xgboost']['median']:.4f} "
        f"IQR={results['xgboost']['iqr']} mean={results['xgboost']['mean']:.4f}+/-{results['xgboost']['sd']:.4f}")

    raw_pvals = {}
    for arch in ("cnn", "gru", "lstm"):
        dl_vals = [dl_folds[arch][r] for r in final_recs]
        results[arch] = stats(dl_vals)
        stat, p = wilcoxon(xgb_vals, dl_vals, zero_method="wilcox")
        raw_pvals[arch] = float(p)
        boot = bootstrap_median_diff_ci(xgb_vals, dl_vals)
        results[f"wilcoxon_xgboost_vs_{arch}"] = {"statistic": float(stat), "p_value": float(p),
                                                    "n_pairs": len(final_recs),
                                                    "median_diff_xgb_minus_dl": boot["median_diff"],
                                                    "median_diff_ci95": boot["ci95"]}
        log(f"{arch:<6} (matched, n={len(final_recs)}): median={results[arch]['median']:.4f} "
            f"IQR={results[arch]['iqr']} mean={results[arch]['mean']:.4f}+/-{results[arch]['sd']:.4f} "
            f"| Wilcoxon XGBoost vs {arch}: W={stat:.1f} p={p:.2e} "
            f"| median(XGBoost-{arch})={boot['median_diff']:.4f} CI95={boot['ci95']}")

    adj = holm_correction(raw_pvals)
    results["holm_adjusted_p"] = adj
    log(f"\nHolm-Bonferroni correction across the 3 tests: {adj}")
    for arch in ("cnn", "gru", "lstm"):
        sig = "SIGNIFICANT" if adj[arch] < 0.05 else "not significant"
        log(f"  {arch}: raw p={raw_pvals[arch]:.2e} -> Holm-adjusted p={adj[arch]:.2e} ({sig} at alpha=0.05)")

    json.dump(results, open(os.path.join(OUT, "fair_loro_compare.json"), "w"), indent=2)
    with open(os.path.join(OUT, "fair_loro_compare.log"), "w") as f:
        f.write("\n".join(lines) + "\n")
    log(f"\nwritten to {OUT}/fair_loro_compare.{{log,json}}")


if __name__ == "__main__":
    main()
