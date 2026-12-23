#!/usr/bin/env python3
"""Phase 2.6 per-class breakdown on the held-out recordings.
Trains RF + LR on the OLD 12 recordings, evaluates on the NEW held-out
recordings, and reports COUNTS per class:
  benign   (normal)   -> points, flagged-as-attack (false positives)
  static   (naive)    -> attack points (seq>=onset), detected
  adaptive            -> attack points (seq>=onset), detected
Pre-onset points of attack recordings are counted as benign context.
Outputs: figdata11/p26_newrec/heldout_byclass.csv
"""
import glob, os, csv
import numpy as np
from sklearn.ensemble import RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.preprocessing import StandardScaler
from sklearn.pipeline import make_pipeline

# reuse the exact feature pipeline from the held-out evaluator
from p2_6_eval import load, engineer, FEATURES, SEED, ROOT, NEW


def main():
    old = sorted(glob.glob(os.path.join(ROOT, "liv_*.log")))
    new = sorted(glob.glob(os.path.join(NEW, "liv_*.log")))
    if not new:
        raise SystemExit("No new recordings in figdata11/p26_newrec/")
    tr = engineer(load(old)); te = engineer(load(new))
    Xtr, ytr = tr[FEATURES].values, tr["label"].values
    Xte = te[FEATURES].values
    yte = te["label"].values
    typ = te["type"].values
    models = {
        "RandomForest": RandomForestClassifier(n_estimators=300, random_state=SEED, class_weight="balanced"),
        "LogisticRegression": make_pipeline(StandardScaler(), LogisticRegression(max_iter=1000, class_weight="balanced")),
    }
    rows = []
    print(f"held-out: {len(te)} points / {te['file'].nunique()} recordings")
    for name, mdl in models.items():
        mdl.fit(Xtr, ytr)
        pred = mdl.predict(Xte)
        # benign context = every label==0 point (normal recs + pre-onset of attacks)
        m_ben = (yte == 0)
        n_ben = int(m_ben.sum()); fp = int((pred[m_ben] == 1).sum())
        rows.append([name, "benign", n_ben, fp, f"{fp/n_ben:.4f}" if n_ben else "na", "false_pos_rate"])
        print(f"[{name}] benign: n={n_ben} false_pos={fp} ({fp/n_ben:.4f})")
        for cls, key in (("static", "naive"), ("adaptive", "adaptive")):
            m = (typ == key) & (yte == 1)
            n_atk = int(m.sum()); det = int((pred[m] == 1).sum())
            rows.append([name, cls, n_atk, det, f"{det/n_atk:.4f}" if n_atk else "na", "detection_rate"])
            print(f"[{name}] {cls}: attack_points={n_atk} detected={det} ({det/n_atk:.4f})")
    with open(os.path.join(NEW, "heldout_byclass.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["model", "class", "n_points", "count_flagged_attack", "rate", "rate_kind"])
        w.writerows(rows)
    print(f"\nwrote heldout_byclass.csv in {NEW}")


if __name__ == "__main__":
    main()
