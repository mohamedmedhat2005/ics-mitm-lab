#!/usr/bin/env python3
"""
Phase 1.3 - Recording-level ML evaluation on the 12 existing liveness logs.

Why: the paper's preliminary numbers used a split BY PSEUDO-SESSION (3 chunks
per log), so rows from the SAME recording appear in both train and test. That
leaks within-recording structure. Here we evaluate at the RECORDING level:

  (a) Leave-One-Recording-Out (LORO): hold out one whole liv_*.log at a time,
      train on the other 11, predict the held-out rows. Pool predictions across
      all 12 folds for F1 / precision / recall / ROC-AUC, plus naive & adaptive
      recall. Also report per-fold outcomes.
  (b) Ablation: repeat LORO with the raw heartbeat value removed (5 features)
      and with BOTH heartbeat features removed (4 features).

Same 6 base features, same seed as train_liveness.py. No tuning to any target.
The old intra-recording numbers stay in the paper, labelled preliminary; these
recording-level numbers go next to them, whatever they are.

Run from the repo root (reads liv_*.log there).
  python3 analysis/phase1/ml_loro.py
Outputs: analysis/phase1/ml_loro_pooled.csv, ml_loro_perfold.csv
"""
import glob, os, re, csv
import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.preprocessing import StandardScaler
from sklearn.pipeline import make_pipeline
from sklearn.metrics import f1_score, precision_score, recall_score, roc_auc_score

SEED = 42
ONSET = 12
LINE = re.compile(r"poll level=(-?\d+) hb=(-?\d+)")
FEATURES = ["level", "hb", "dlevel", "hb_inc", "roll_std", "roll_range"]
FEATURE_SETS = {
    "full_6feat":        FEATURES,
    "no_hb_value_5feat": [f for f in FEATURES if f != "hb"],
    "no_hb_both_4feat":  [f for f in FEATURES if f not in ("hb", "hb_inc")],
}

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))


def load(onset=ONSET):
    rows = []
    for f in sorted(glob.glob(os.path.join(ROOT, "liv_*.log"))):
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
    return pd.DataFrame(rows)


def engineer(df):
    df = df.sort_values(["file", "seq"]).copy()
    g = df.groupby("file")
    df["dlevel"] = g["level"].diff().fillna(0.0)
    df["hb_inc"] = g["hb"].diff().fillna(1.0)
    df["roll_std"] = g["level"].transform(lambda s: s.rolling(8, min_periods=2).std().fillna(0.0))
    df["roll_range"] = g["level"].transform(
        lambda s: s.rolling(8, min_periods=2).apply(lambda w: w.max() - w.min(), raw=True).fillna(0.0))
    return df


def models():
    return {
        "RandomForest": RandomForestClassifier(n_estimators=300, random_state=SEED, class_weight="balanced"),
        "LogisticRegression": make_pipeline(StandardScaler(),
                                            LogisticRegression(max_iter=1000, class_weight="balanced")),
    }


def main():
    df = engineer(load())
    recordings = sorted(df["file"].unique())
    print(f"dataset: {len(df)} rows | {len(recordings)} recordings | "
          f"labels {dict(zip(*np.unique(df['label'], return_counts=True)))}")

    pooled_rows = []
    perfold_rows = []
    for fs_name, feats in FEATURE_SETS.items():
        for mname, _ in models().items():
            y_true_all, y_pred_all, y_proba_all, type_all = [], [], [], []
            for held in recordings:
                tr = df[df["file"] != held]
                te = df[df["file"] == held]
                mdl = models()[mname]
                mdl.fit(tr[feats].values, tr["label"].values)
                pred = mdl.predict(te[feats].values)
                proba = mdl.predict_proba(te[feats].values)[:, 1]
                yt = te["label"].values
                y_true_all += list(yt); y_pred_all += list(pred)
                y_proba_all += list(proba); type_all += list(te["type"].values)
                # per-fold summary
                n_atk = int((yt == 1).sum()); n_norm = int((yt == 0).sum())
                rec = recall_score(yt, pred) if n_atk else float("nan")
                fp = int(((pred == 1) & (yt == 0)).sum())
                perfold_rows.append([fs_name, mname, held, n_norm, n_atk,
                                     f"{rec:.3f}" if n_atk else "na",
                                     fp, f"{fp/n_norm:.3f}" if n_norm else "na"])
            yt = np.array(y_true_all); yp = np.array(y_pred_all)
            ypr = np.array(y_proba_all); tp = np.array(type_all)
            f1 = f1_score(yt, yp); prec = precision_score(yt, yp, zero_division=0)
            rec = recall_score(yt, yp); auc = roc_auc_score(yt, ypr)
            naive_rec = recall_score(yt[(tp == "naive")], yp[(tp == "naive")]) \
                if ((tp == "naive") & (yt == 1)).any() else float("nan")
            adap_rec = recall_score(yt[(tp == "adaptive")], yp[(tp == "adaptive")]) \
                if ((tp == "adaptive") & (yt == 1)).any() else float("nan")
            fp_total = int(((yp == 1) & (yt == 0)).sum()); n_norm_total = int((yt == 0).sum())
            pooled_rows.append([fs_name, len(feats), mname, f"{f1:.3f}", f"{prec:.3f}",
                                f"{rec:.3f}", f"{auc:.3f}", f"{naive_rec:.3f}",
                                f"{adap_rec:.3f}", f"{fp_total}/{n_norm_total}"])
            print(f"[{fs_name:18s} {mname:18s}] F1={f1:.3f} P={prec:.3f} R={rec:.3f} "
                  f"AUC={auc:.3f} naiveR={naive_rec:.3f} adapR={adap_rec:.3f} FP={fp_total}/{n_norm_total}")

    with open(os.path.join(HERE, "ml_loro_pooled.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["feature_set", "n_features", "model", "F1", "precision", "recall",
                    "roc_auc", "naive_recall", "adaptive_recall", "false_pos"])
        w.writerows(pooled_rows)
    with open(os.path.join(HERE, "ml_loro_perfold.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["feature_set", "model", "held_out_recording", "n_normal", "n_attack",
                    "attack_recall", "false_pos", "false_pos_rate"])
        w.writerows(perfold_rows)
    print(f"\nwrote: ml_loro_pooled.csv, ml_loro_perfold.csv  (in {HERE})")


if __name__ == "__main__":
    main()
