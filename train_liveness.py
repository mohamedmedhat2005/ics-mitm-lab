#!/usr/bin/env python3
"""
Build a dataset from the operator-channel liveness logs and train a supervised
anomaly detector (Layer 8) on REAL testbed data.

  python3 train_liveness.py --outdir results_ai_real

Reads every liv_*.log in the folder:
    liv_normal*.log          -> label 0
    liv_attack*naive*.log    -> label 1 (naive)
    liv_attack*adaptive*.log -> label 1 (adaptive)

Features are built from what the OPERATOR sees (level, heartbeat): during the
stealthy replay the level is frozen (rolling spread ~0) while normal operation
oscillates, and the heartbeat is frozen (naive) or forged (adaptive). The
train/test split is BY SESSION and stratified by type, so each variant appears
in both train and test.
"""
import argparse, glob, os, re
import numpy as np
import pandas as pd

LINE = re.compile(r"poll level=(-?\d+) hb=(-?\d+)")
FEATURES = ["level", "hb", "dlevel", "hb_inc", "roll_std", "roll_range"]


def load(onset=12):
    """onset = rows from the start of an attack log that are still pre-attack
    (the monitor runs, the attacker settles + learns for ~8 s before the replay
    freezes the channel). Those rows are genuine normal operation -> label 0."""
    rows = []
    for f in sorted(glob.glob("liv_*.log")):
        base = os.path.basename(f).lower()
        typ = "normal" if "normal" in base else ("naive" if "naive" in base else "adaptive")
        seq = 0
        for line in open(f, errors="ignore"):
            m = LINE.search(line)
            if m:
                label = 1 if (typ != "normal" and seq >= onset) else 0
                rows.append({"file": base, "type": typ, "label": label, "seq": seq,
                             "level": int(m.group(1)), "hb": int(m.group(2))})
                seq += 1
    if not rows:
        raise SystemExit("No liv_*.log data found. Run the collection block first.")
    return pd.DataFrame(rows)


def engineer(df):
    df = df.sort_values(["file", "seq"]).copy()
    g = df.groupby("file")
    df["dlevel"] = g["level"].diff().fillna(0.0)
    df["hb_inc"] = g["hb"].diff().fillna(1.0)
    df["roll_std"] = g["level"].transform(lambda s: s.rolling(8, min_periods=2).std().fillna(0.0))
    df["roll_range"] = g["level"].transform(lambda s: s.rolling(8, min_periods=2).apply(lambda w: w.max() - w.min(), raw=True).fillna(0.0))
    # split each log into 3 contiguous pseudo-sessions for a session-level split
    cnt = g["seq"].transform("count")
    df["chunk"] = np.minimum((df["seq"] * 3 // cnt.clip(lower=1)).astype(int), 2)
    df["session"] = df["file"] + "_c" + df["chunk"].astype(str)
    return df


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--outdir", default="results_ai_real")
    ap.add_argument("--test-size", type=float, default=0.34)
    ap.add_argument("--onset", type=int, default=12, help="pre-attack rows in attack logs (settle+learn) labelled normal")
    ap.add_argument("--seed", type=int, default=42)
    args = ap.parse_args()
    os.makedirs(args.outdir, exist_ok=True)

    from sklearn.ensemble import RandomForestClassifier
    from sklearn.linear_model import LogisticRegression
    from sklearn.preprocessing import StandardScaler
    from sklearn.pipeline import make_pipeline
    from sklearn.metrics import (classification_report, confusion_matrix,
                                 roc_auc_score, roc_curve, f1_score)

    df = engineer(load(args.onset))
    X = df[FEATURES].values
    y = df["label"].astype(int).values
    groups = df["session"].values
    print(f"dataset: {len(df)} rows | {len(set(groups))} sessions | "
          f"labels {dict(zip(*np.unique(y, return_counts=True)))}")

    # stratified-by-type split BY SESSION
    sess_type = {s: sub["type"].iloc[0] for s, sub in df.groupby("session")}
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
        "RandomForest": RandomForestClassifier(n_estimators=300, random_state=args.seed, class_weight="balanced"),
        "LogisticRegression": make_pipeline(StandardScaler(), LogisticRegression(max_iter=1000, class_weight="balanced")),
    }
    results = {}
    for name, model in models.items():
        model.fit(X[tr], y[tr])
        pred = model.predict(X[te]); proba = model.predict_proba(X[te])[:, 1]
        results[name] = {"pred": pred, "proba": proba,
                         "f1": f1_score(y[te], pred),
                         "auc": roc_auc_score(y[te], proba) if len(set(y[te])) > 1 else float("nan")}
        print(f"\n===== {name} =====")
        print(classification_report(y[te], pred, target_names=["normal", "attack"], digits=3))
        print("confusion matrix [rows=true, cols=pred]:\n", confusion_matrix(y[te], pred))
        print(f"ROC-AUC: {results[name]['auc']:.3f}")

    best = max(results, key=lambda k: results[k]["f1"])
    ta = groups[te]
    for variant in ("naive", "adaptive"):
        mask = np.array([variant in s for s in ta]) & (y[te] == 1)
        if mask.sum():
            rec = (results[best]["pred"][mask] == 1).mean()
            print(f">> {best}: {variant}-attack rows correctly flagged: {rec*100:.1f}%")

    # ---- export the LogisticRegression as a tiny pure-python model for the LIVE detector ----
    import json, math
    lr_pipe = models["LogisticRegression"]
    scaler = lr_pipe.named_steps["standardscaler"]; lr = lr_pipe.named_steps["logisticregression"]
    model_json = {"features": FEATURES, "window": 8,
                  "scaler_mean": scaler.mean_.tolist(), "scaler_scale": scaler.scale_.tolist(),
                  "coef": lr.coef_[0].tolist(), "intercept": float(lr.intercept_[0]), "threshold": 0.5}
    json.dump(model_json, open(f"{args.outdir}/ai_model.json", "w"), indent=2)
    # parity check: pure-python inference must match sklearn on the test set
    mism = 0
    for xi, pi in zip(X[te], results["LogisticRegression"]["pred"]):
        z = model_json["intercept"] + sum(model_json["coef"][i] * ((xi[i] - model_json["scaler_mean"][i]) / model_json["scaler_scale"][i]) for i in range(len(xi)))
        if int((1 / (1 + math.exp(-z))) >= 0.5) != int(pi):
            mism += 1
    print(f"exported {args.outdir}/ai_model.json  (pure-python parity mismatches: {mism}/{len(te)})")

    # figures
    try:
        import matplotlib; matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        from sklearn.metrics import ConfusionMatrixDisplay
        fig, ax = plt.subplots(figsize=(4, 3.4))
        ConfusionMatrixDisplay(confusion_matrix(y[te], results[best]["pred"]),
                               display_labels=["normal", "attack"]).plot(ax=ax, cmap="Blues", colorbar=False)
        ax.set_title(f"Confusion matrix — {best} (real data)")
        fig.tight_layout(); fig.savefig(f"{args.outdir}/confusion_matrix.png", dpi=150); plt.close(fig)

        rf = models["RandomForest"]; imp = rf.feature_importances_; order = np.argsort(imp)[::-1]
        fig, ax = plt.subplots(figsize=(5, 3.4))
        ax.barh([FEATURES[i] for i in order][::-1], imp[order][::-1], color="#17876F")
        ax.set_title("Feature importance (RandomForest)"); ax.set_xlabel("importance")
        fig.tight_layout(); fig.savefig(f"{args.outdir}/feature_importance.png", dpi=150); plt.close(fig)

        fig, ax = plt.subplots(figsize=(4.4, 3.6))
        for name in results:
            fpr, tpr, _ = roc_curve(y[te], results[name]["proba"])
            ax.plot(fpr, tpr, label=f"{name} (AUC={results[name]['auc']:.3f})")
        ax.plot([0, 1], [0, 1], "--", color="#999")
        ax.set_xlabel("False positive rate"); ax.set_ylabel("True positive rate")
        ax.set_title("ROC curve (real data)"); ax.legend(loc="lower right", fontsize=8)
        fig.tight_layout(); fig.savefig(f"{args.outdir}/roc_curve.png", dpi=150); plt.close(fig)
        print(f"\nfigures saved in {args.outdir}/")
    except Exception as e:
        print(f"(figures skipped: {e})")


if __name__ == "__main__":
    main()
