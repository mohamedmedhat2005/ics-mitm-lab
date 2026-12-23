#!/usr/bin/env python3
"""Phase 2.6 - true held-out test. Train RF + LR on the OLD 12 recordings
(liv_*.log in repo root), then evaluate on the NEW held-out recordings in
figdata11/p26_newrec/ (never seen in training). Same 6 features, seed 42.
Outputs: figdata11/p26_newrec/heldout_pooled.csv, heldout_perrec.csv
"""
import glob, os, re, csv
import numpy as np, pandas as pd
from sklearn.ensemble import RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.preprocessing import StandardScaler
from sklearn.pipeline import make_pipeline
from sklearn.metrics import f1_score, precision_score, recall_score, roc_auc_score

SEED = 42; ONSET = 12
LINE = re.compile(r"poll level=(-?\d+) hb=(-?\d+)")
FEATURES = ["level", "hb", "dlevel", "hb_inc", "roll_std", "roll_range"]
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
NEW = os.path.join(ROOT, "figdata11", "p26_newrec")


def load(files):
    rows = []
    for f in files:
        base = os.path.basename(f).lower()
        typ = "normal" if "normal" in base else ("naive" if "naive" in base else "adaptive")
        seq = 0
        for line in open(f, errors="ignore"):
            m = LINE.search(line)
            if m:
                lab = 1 if (typ != "normal" and seq >= ONSET) else 0
                rows.append({"file": base, "type": typ, "label": lab, "seq": seq,
                             "level": int(m.group(1)), "hb": int(m.group(2))})
                seq += 1
    return pd.DataFrame(rows)


def engineer(df):
    df = df.sort_values(["file", "seq"]).copy(); g = df.groupby("file")
    df["dlevel"] = g["level"].diff().fillna(0.0)
    df["hb_inc"] = g["hb"].diff().fillna(1.0)
    df["roll_std"] = g["level"].transform(lambda s: s.rolling(8, min_periods=2).std().fillna(0.0))
    df["roll_range"] = g["level"].transform(lambda s: s.rolling(8, min_periods=2).apply(lambda w: w.max()-w.min(), raw=True).fillna(0.0))
    return df


def main():
    old = sorted(glob.glob(os.path.join(ROOT, "liv_*.log")))
    new = sorted(glob.glob(os.path.join(NEW, "liv_*.log")))
    if not new:
        raise SystemExit("No new recordings in figdata11/p26_newrec/ - run p2_6_record.sh first.")
    tr = engineer(load(old)); te = engineer(load(new))
    print(f"train(old): {len(tr)} rows / {tr['file'].nunique()} recs | "
          f"test(new held-out): {len(te)} rows / {te['file'].nunique()} recs")
    Xtr, ytr = tr[FEATURES].values, tr["label"].values
    Xte, yte, tpe = te[FEATURES].values, te["label"].values, te["type"].values
    models = {"RandomForest": RandomForestClassifier(n_estimators=300, random_state=SEED, class_weight="balanced"),
              "LogisticRegression": make_pipeline(StandardScaler(), LogisticRegression(max_iter=1000, class_weight="balanced"))}
    pooled, perrec = [], []
    for name, mdl in models.items():
        mdl.fit(Xtr, ytr)
        pred = mdl.predict(Xte); proba = mdl.predict_proba(Xte)[:, 1]
        f1 = f1_score(yte, pred); pr = precision_score(yte, pred, zero_division=0)
        rc = recall_score(yte, pred); auc = roc_auc_score(yte, proba)
        nrec = recall_score(yte[tpe == "naive"], pred[tpe == "naive"]) if ((tpe == "naive") & (yte == 1)).any() else float("nan")
        arec = recall_score(yte[tpe == "adaptive"], pred[tpe == "adaptive"]) if ((tpe == "adaptive") & (yte == 1)).any() else float("nan")
        fp = int(((pred == 1) & (yte == 0)).sum()); nn = int((yte == 0).sum())
        pooled.append([name, f"{f1:.3f}", f"{pr:.3f}", f"{rc:.3f}", f"{auc:.3f}", f"{nrec:.3f}", f"{arec:.3f}", f"{fp}/{nn}"])
        print(f"[{name:18s}] F1={f1:.3f} P={pr:.3f} R={rc:.3f} AUC={auc:.3f} naiveR={nrec:.3f} adapR={arec:.3f} FP={fp}/{nn}")
        for fn in sorted(te["file"].unique()):
            mask = te["file"].values == fn
            yt = yte[mask]; pp = pred[mask]
            na = int((yt == 1).sum()); no = int((yt == 0).sum())
            rr = recall_score(yt, pp) if na else float("nan")
            fpc = int(((pp == 1) & (yt == 0)).sum())
            perrec.append([name, fn, no, na, f"{rr:.3f}" if na else "na", fpc])
    with open(os.path.join(NEW, "heldout_pooled.csv"), "w", newline="") as f:
        w = csv.writer(f); w.writerow(["model", "F1", "precision", "recall", "roc_auc", "naive_recall", "adaptive_recall", "false_pos"]); w.writerows(pooled)
    with open(os.path.join(NEW, "heldout_perrec.csv"), "w", newline="") as f:
        w = csv.writer(f); w.writerow(["model", "recording", "n_normal", "n_attack", "attack_recall", "false_pos"]); w.writerows(perrec)
    print(f"\nwrote heldout_pooled.csv, heldout_perrec.csv in {NEW}")


if __name__ == "__main__":
    main()
