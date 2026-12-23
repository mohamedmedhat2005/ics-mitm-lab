#!/usr/bin/env python3
"""
Phase 2.9 Part 1 Task C: LORO variance diagnostics for the deployed XGBoost detector, on the
50 two-class recordings (reviewer: "analyze failure modes behind wide LORO AUC variance").

READ-ONLY on existing figdata12/figdata13 data. New outputs only under
figdata14/loro_variance/. Per-fold XGBoost AUC was never saved to disk (only summary stats in
figdata13/deep/review/fair_loro_compare.json) -- this script imports xgb_loro_matched()
directly from analysis/phase27/fair_loro_compare.py (same code, same DEPLOY_PARAMS, same
train split) and re-runs it, via importlib, so the methodology is identical, not reinvented.

Sanity check performed before using any of these per-fold values: the recomputed median/mean/
sd must equal fair_loro_compare.json's "xgboost" block (the summary stats that WERE saved).

Recording-name grouping: all 50 two-class recordings are named attack_<profile>_<n>, i.e. one
of the 5 attack profiles (hb_perfect, poll_sync, multi_reg, noise_match, low_slow) -- no
separate "benign condition" label exists in the recording id or in the raw CSV columns
(checked: figdata12/train/*.csv columns are ts_epoch,iso_time,session,t_rel,level,pump,valve,
setpoint,latch,heartbeat,redundant,label -- no condition/duty/sigma field). Each recording is
itself a mixed benign+attack two-class trace (that's why it has both classes in its window
labels), not two recordings under different "benign conditions". Grouping by benign condition
is therefore marked UNVERIFIED/not applicable below rather than invented; only attack-profile
grouping is reported.
"""
import os, json, importlib.util
import numpy as np
import pandas as pd

OUT_DIR = "figdata14/loro_variance"
os.makedirs(OUT_DIR, exist_ok=True)
LOGF = open(os.path.join(OUT_DIR, "loro_variance.log"), "w")


def log(*a):
    s = " ".join(str(x) for x in a)
    print(s)
    LOGF.write(s + "\n")
    LOGF.flush()


_here = os.path.dirname(__file__)
_flc_path = os.path.join(_here, "..", "phase27", "fair_loro_compare.py")
_spec = importlib.util.spec_from_file_location("flc", _flc_path)
flc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(flc)   # fair_loro_compare.py's own module-level setup (el,e2,dm, etc.)


def profile_of(rec):
    # attack_<profile>_<n> ; profile may itself contain underscores (hb_perfect, poll_sync,
    # multi_reg, noise_match, low_slow) so strip the leading "attack_" and trailing "_<digits>"
    import re
    m = re.match(r"attack_(.+)_\d+$", rec)
    return m.group(1) if m else "UNKNOWN"


def main():
    log("Phase 2.9 Part 1 Task C: LORO variance diagnostics (XGBoost, 50 two-class recordings)")
    train_df = flc.el.load_split("figdata12/train")

    saved = json.load(open("figdata13/deep/review/fair_loro_compare.json"))
    recs = saved["recordings"]
    log(f"n_folds in fair_loro_compare.json = {saved['n_folds']}, recordings listed = {len(recs)}")

    log("recomputing XGBoost LORO per-fold AUC via fair_loro_compare.xgb_loro_matched "
        "(same code/params as the committed script) ...")
    xgb_folds = flc.xgb_loro_matched(train_df, recs)
    log(f"recomputed for {len(xgb_folds)}/{len(recs)} recordings")

    vals = [xgb_folds[r] for r in recs if r in xgb_folds]
    recomputed = {"median": float(np.median(vals)), "mean": float(np.mean(vals)),
                  "sd": float(np.std(vals))}
    saved_stats = saved["xgboost"]
    log(f"recomputed: median={recomputed['median']:.4f} mean={recomputed['mean']:.4f}+/-"
        f"{recomputed['sd']:.4f}")
    log(f"saved (fair_loro_compare.json): median={saved_stats['median']:.4f} "
        f"mean={saved_stats['mean']:.4f}+/-{saved_stats['sd']:.4f}")
    match = (abs(recomputed["median"] - saved_stats["median"]) < 1e-6 and
             abs(recomputed["mean"] - saved_stats["mean"]) < 1e-6 and
             abs(recomputed["sd"] - saved_stats["sd"]) < 1e-6)
    log(f"EXACT MATCH to saved summary stats: {match}")
    if not match:
        log("WARNING: recomputed stats do not match the saved summary -- per-fold values "
            "below should NOT be trusted until this discrepancy is resolved.")

    # per-fold n_pos/n_neg (the window-aligned test rows, same definition xgb_loro_matched uses)
    rows = []
    for r in recs:
        if r not in xgb_folds:
            continue
        sub = train_df[train_df["recording"] == r].sort_values("t_rel")
        test_rows = sub.iloc[flc.W - 1:]
        y = test_rows["label"].values
        n_pos = int((y == 1).sum()); n_neg = int((y == 0).sum())
        rows.append({"recording": r, "profile": profile_of(r), "auc": xgb_folds[r],
                      "n_pos": n_pos, "n_neg": n_neg, "n_total": n_pos + n_neg,
                      "min_class_count": min(n_pos, n_neg)})

    df = pd.DataFrame(rows).sort_values("auc")
    log("\nper-recording XGBoost LORO AUC (sorted ascending), with n_pos/n_neg of the "
        "window-aligned test rows:")
    log(df.to_string(index=False))

    by_profile = df.groupby("profile")["auc"].agg(["count", "median", "mean", "std", "min", "max"])
    log("\nby attack profile:")
    log(by_profile.to_string())

    worst5 = df.head(5)
    log("\n5 WORST recordings:")
    reasons = []
    for _, row in worst5.iterrows():
        reason_bits = []
        if row["min_class_count"] <= 3:
            reason_bits.append(f"tiny minority class (min(n_pos,n_neg)={row['min_class_count']})")
        if row["n_total"] < by_profile.loc[row["profile"], "count"] and row["n_total"] < df["n_total"].median():
            reason_bits.append(f"short recording (n_total={row['n_total']}, "
                                f"median across all 50 ={df['n_total'].median():.0f})")
        reason_bits.append(f"profile={row['profile']}")
        reason = "; ".join(reason_bits) if reason_bits else "no obvious class-balance/length cause found"
        reasons.append({"recording": row["recording"], "auc": float(row["auc"]),
                         "n_pos": int(row["n_pos"]), "n_neg": int(row["n_neg"]),
                         "profile": row["profile"], "reason": reason})
        log(f"  {row['recording']}: AUC={row['auc']:.4f} n_pos={row['n_pos']} n_neg={row['n_neg']} "
            f"profile={row['profile']} -- {reason}")

    # does low AUC concentrate in hb_perfect/poll_sync?
    low_auc_df = df[df["auc"] < df["auc"].median()]
    conc = low_auc_df["profile"].value_counts(normalize=True)
    log(f"\nbelow-median-AUC recordings by profile (n={len(low_auc_df)}): \n{conc.to_string()}")
    hb_poll_share = conc.reindex(["hb_perfect", "poll_sync"]).fillna(0).sum()
    overall_hb_poll_share = (df["profile"].isin(["hb_perfect", "poll_sync"])).mean()
    log(f"hb_perfect+poll_sync share of below-median AUC: {hb_poll_share:.2f} vs their overall "
        f"share of all 50 recordings: {overall_hb_poll_share:.2f}")
    concentrates = hb_poll_share > overall_hb_poll_share + 0.10
    log(f"CONCLUSION: low AUC {'DOES' if concentrates else 'does NOT clearly'} concentrate in "
        f"hb_perfect/poll_sync beyond their base rate.")

    out = {
        "n_folds": len(recs), "recomputed_matches_saved_summary": match,
        "recomputed_summary": recomputed, "saved_summary": saved_stats,
        "benign_condition_grouping": "UNVERIFIED/not-applicable -- no separate benign-condition "
                                      "label exists in recording ids or raw CSV columns; each "
                                      "recording is a single mixed benign+attack two-class trace",
        "per_recording": df.to_dict(orient="records"),
        "by_attack_profile": by_profile.reset_index().to_dict(orient="records"),
        "worst5": reasons,
        "low_auc_concentration_hb_perfect_poll_sync": {
            "share_of_below_median": float(hb_poll_share),
            "overall_share_of_50": float(overall_hb_poll_share),
            "concentrates": bool(concentrates),
        },
    }
    json.dump(out, open(os.path.join(OUT_DIR, "loro_variance_results.json"), "w"), indent=2)
    log(f"\nwritten to {OUT_DIR}/loro_variance_results.json")


if __name__ == "__main__":
    main()
