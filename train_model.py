#!/usr/bin/env python3
"""
Train & evaluate a supervised anomaly detector (Layer 8) on the collected
ICS telemetry dataset.

  python3 train_model.py --data dataset.csv --outdir results_ai

Key points:
  * Features are engineered from the raw registers (physics-aware).
  * Train/test split is BY SESSION (never by row) to avoid data leakage.
  * Reports precision/recall/F1, confusion matrix, ROC-AUC, feature importance,
    and the detection rate on the adaptive attack specifically.
"""
import argparse, os, sys
import numpy as np
import pandas as pd

RAW = ["level", "pump", "valve", "setpoint", "latch", "heartbeat", "redundant"]


def engineer(df):
    """Add physics-aware features, per session (sorted by time)."""
    df = df.sort_values(["session", "t_rel"]).copy()
    for c in RAW:
        df[c] = pd.to_numeric(df[c], errors="coerce")
    df = df.dropna(subset=RAW).reset_index(drop=True)
    g = df.groupby("session")
    df["dlevel"] = g["level"].diff().fillna(0.0)          # level rate
    df["hb_inc"] = g["heartbeat"].diff().fillna(1.0)       # heartbeat increment (normal ~1)
    df["resid"] = df["level"] - df["redundant"]            # reported vs true-sensor gap
    df["abs_resid"] = df["resid"].abs()
    df["phys_viol"] = ((df["pump"] == 1) & (df["dlevel"] <= 0.0)).astype(int)  # pump ON but level not rising
    df["hb_frozen"] = (df["hb_inc"] <= 0).astype(int)      # heartbeat not advancing
    return df


FEATURES = ["level", "pump", "valve", "setpoint", "latch", "heartbeat", "redundant",
            "dlevel", "hb_inc", "resid", "abs_resid", "phys_viol", "hb_frozen"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default="dataset.csv")
    ap.add_argument("--outdir", default="results_ai")
    ap.add_argument("--test-size", type=float, default=0.35, help="fraction of SESSIONS held out")
    ap.add_argument("--seed", type=int, default=42)
    args = ap.parse_args()
    os.makedirs(args.outdir, exist_ok=True)

    from sklearn.ensemble import RandomForestClassifier
    from sklearn.linear_model import LogisticRegression
    from sklearn.preprocessing import StandardScaler
    from sklearn.pipeline import make_pipeline
    from sklearn.metrics import (classification_report, confusion_matrix,
                                 roc_auc_score, roc_curve, f1_score)

    df = engineer(pd.read_csv(args.data))
    X = df[FEATURES].values
    y = df["label"].astype(int).values
    groups = df["session"].values
    print(f"dataset: {len(df)} rows | {len(set(groups))} sessions | "
          f"labels {dict(zip(*np.unique(y, return_counts=True)))}")

    # --- split BY SESSION (no row leakage), STRATIFIED by session type ---
    # so every attack variant appears in BOTH train and test.
    def stype(name, sub):
        if "adaptive" in name: return "adaptive"
        if "naive" in name: return "naive"
        return "attack" if (sub["label"] == 1).any() else "normal"
    sess_type = {s: stype(s, sub) for s, sub in df.groupby("session")}
    from collections import defaultdict
    by_type = defaultdict(list)
    for s, t in sess_type.items():
        by_type[t].append(s)
    rng = np.random.default_rng(args.seed)
    test_sessions = set()
    for t, ss in by_type.items():
        ss = sorted(ss); rng.shuffle(ss)
        k = max(1, round(len(ss) * args.test_size)) if len(ss) >= 2 else 0
        test_sessions.update(ss[:k])
    te = np.where(np.isin(groups, list(test_sessions)))[0]
    tr = np.where(~np.isin(groups, list(test_sessions)))[0]
    print(f"train sessions: {sorted(set(groups[tr]))}")
    print(f"test  sessions: {sorted(set(groups[te]))}")

    models = {
        "RandomForest": RandomForestClassifier(n_estimators=200, random_state=args.seed, class_weight="balanced"),
        "LogisticRegression": make_pipeline(StandardScaler(), LogisticRegression(max_iter=1000, class_weight="balanced")),
    }

    results = {}
    for name, model in models.items():
        model.fit(X[tr], y[tr])
        pred = model.predict(X[te])
        proba = model.predict_proba(X[te])[:, 1]
        results[name] = {
            "pred": pred, "proba": proba,
            "f1": f1_score(y[te], pred),
            "auc": roc_auc_score(y[te], proba),
        }
        print(f"\n===== {name} =====")
        print(classification_report(y[te], pred, target_names=["normal", "attack"], digits=3))
        print("confusion matrix [rows=true, cols=pred]:\n", confusion_matrix(y[te], pred))
        print(f"ROC-AUC: {results[name]['auc']:.3f}")

    # headline: detection on the ADAPTIVE attack specifically
    best = max(results, key=lambda k: results[k]["f1"])
    te_sessions = groups[te]
    mask_adapt = np.array(["adaptive" in s for s in te_sessions]) & (y[te] == 1)
    if mask_adapt.sum() > 0:
        rec = (results[best]["pred"][mask_adapt] == 1).mean()
        print(f"\n>> {best}: adaptive-attack rows correctly flagged: {rec*100:.1f}%  "
              f"(the variant that evaded the rule-based data-liveness check)")

    # ---------- figures ----------
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        from sklearn.metrics import ConfusionMatrixDisplay

        # 1) confusion matrix (best model)
        fig, ax = plt.subplots(figsize=(4, 3.4))
        ConfusionMatrixDisplay(confusion_matrix(y[te], results[best]["pred"]),
                               display_labels=["normal", "attack"]).plot(ax=ax, cmap="Blues", colorbar=False)
        ax.set_title(f"Confusion matrix — {best}")
        fig.tight_layout(); fig.savefig(f"{args.outdir}/confusion_matrix.png", dpi=150); plt.close(fig)

        # 2) feature importance (RandomForest)
        rf = models["RandomForest"]
        imp = rf.feature_importances_
        order = np.argsort(imp)[::-1]
        fig, ax = plt.subplots(figsize=(5.2, 3.6))
        ax.barh([FEATURES[i] for i in order][::-1], imp[order][::-1], color="#17876F")
        ax.set_title("Feature importance (RandomForest)")
        ax.set_xlabel("importance")
        fig.tight_layout(); fig.savefig(f"{args.outdir}/feature_importance.png", dpi=150); plt.close(fig)

        # 3) ROC curves
        fig, ax = plt.subplots(figsize=(4.4, 3.6))
        for name in results:
            fpr, tpr, _ = roc_curve(y[te], results[name]["proba"])
            ax.plot(fpr, tpr, label=f"{name} (AUC={results[name]['auc']:.3f})")
        ax.plot([0, 1], [0, 1], "--", color="#999")
        ax.set_xlabel("False positive rate"); ax.set_ylabel("True positive rate")
        ax.set_title("ROC curve"); ax.legend(loc="lower right", fontsize=8)
        fig.tight_layout(); fig.savefig(f"{args.outdir}/roc_curve.png", dpi=150); plt.close(fig)

        print(f"\nfigures saved in {args.outdir}/ : confusion_matrix.png, feature_importance.png, roc_curve.png")
    except Exception as e:
        print(f"(figures skipped: {e})")

    # save a compact comparison
    with open(f"{args.outdir}/summary.txt", "w") as fh:
        for name in results:
            fh.write(f"{name}: F1={results[name]['f1']:.3f} ROC-AUC={results[name]['auc']:.3f}\n")
    print(f"summary written to {args.outdir}/summary.txt")


if __name__ == "__main__":
    main()
