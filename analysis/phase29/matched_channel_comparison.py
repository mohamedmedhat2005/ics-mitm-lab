#!/usr/bin/env python3
"""Matched comparison: value of the independent channel vs value of the detector.

EXPLORATORY re-analysis of recorded telemetry (no new trials). Fixed before the first run:
  unit of analysis : trial
  split            : leave one attack profile out (train on two adaptive profiles, test on
                     the third); benign soak episodes split by episode: 0-9 train,
                     10-19 validation, 20-29 test; the 15 live non-attack trials are test only
  threshold        : highest validation benign score (zero validation false alarms), K=1
  primary metric   : timely alarm = alarm after onset and before the trip, or with no recorded
                     trip time; the strict count needs a recorded trip time (reported beside it)
  revision 2       : (after external review) x_r is aligned backward in time, so no sample uses a
                     later off-path reading; trials 71-100 of the training profiles only set the
                     threshold and give no training rows. --align nearest --shared-recordings
                     reproduces the original analysis.
  same in both arms: model family, hyperparameters, training rows, seed, threshold rule
  inputs O         : operator channel only
  inputs O+R       : the same inputs plus the off-path level x_r and its rate
  rule             : x_r - x_o > 5 cm, K=1 (same two channels as O+R)
The raw heartbeat counter is excluded from every arm: its absolute value identifies the session.
"""
import json, sys, argparse
import numpy as np, pandas as pd
from scipy.stats import beta, binomtest
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from xgboost import XGBClassifier

ap = argparse.ArgumentParser()
ap.add_argument("out")
ap.add_argument("--align", default="backward", choices=["backward", "nearest"])
ap.add_argument("--shared-recordings", action="store_true", help="original split: trials 71-100 give attack rows to training and benign rows to the threshold")
args = ap.parse_args()
ALIGN, SPLIT = args.align, not args.shared_recordings
ONSET, GRACE = 8.0, 2.0
PROFILES = {"multi_reg": "figdata13/n100", "hb_perfect": "figdata14/n100_hb_perfect",
            "poll_sync": "figdata14/n100_poll_sync"}
OP = ["level", "pump", "valve", "setpoint", "latch", "redundant", "dlevel", "hb_inc",
      "resid", "abs_resid", "phys_viol", "hb_frozen"]
SETS = {"O": OP, "O+R": OP + ["x_r", "dx_r"]}


def cp(k, n):
    return [0.0 if k == 0 else float(beta.ppf(.025, k, n-k+1)),
            1.0 if k == n else float(beta.ppf(.975, k+1, n-k))]


def load(op_path, gr_path):
    d = pd.read_csv(op_path).sort_values("t_rel")
    g = pd.read_csv(gr_path, header=None, names=["t_rel", "x_r", "g_pump", "g_safety"]).sort_values("t_rel")
    trip = g.loc[(g.g_safety == 1) & (g.t_rel > ONSET), "t_rel"]
    d = pd.merge_asof(d, g[["t_rel", "x_r"]], on="t_rel", direction=ALIGN, tolerance=1.0)
    d = d.dropna(subset=["x_r", "level"]).reset_index(drop=True)
    d["dlevel"] = d.level.diff().fillna(0.); d["hb_inc"] = d.heartbeat.diff().fillna(1.)
    d["resid"] = d.level - d.redundant; d["abs_resid"] = d.resid.abs()
    d["phys_viol"] = ((d.pump == 1) & (d.dlevel <= 0)).astype(int)
    d["hb_frozen"] = (d.hb_inc <= 0).astype(int); d["dx_r"] = d.x_r.diff().fillna(0.)
    return d, (float(trip.iloc[0]) if len(trip) else None)


def model(kind, seed):
    if kind == "XGB":
        return XGBClassifier(n_estimators=300, max_depth=2, learning_rate=.1, subsample=.8,
                             colsample_bytree=.8, min_child_weight=1, reg_lambda=1.,
                             eval_metric="logloss", random_state=seed, n_jobs=2, tree_method="hist")
    return make_pipeline(StandardScaler(), LogisticRegression(max_iter=5000, class_weight="balanced"))


atk = {p: {t: load(f"{d}/hmiview_{t}.csv", f"{d}/ground_{t}.csv") for t in range(1, 101)}
       for p, d in PROFILES.items()}
soak = {i: load(f"figdata13/soak/hmiview_soak_{i}.csv", f"figdata13/soak/ground_soak_{i}.csv")[0]
        for i in range(0, 30)}
live = {f"{k}_{i}": load(f"figdata13/live/hmiview_{k}_{i}.csv", f"figdata13/live/ground_{k}_{i}.csv")[0]
        for k, n in (("ben", 10), ("imp", 5)) for i in range(1, n+1)}


def outcome(score, thr, d, trip):
    t = d.t_rel.values; hit = t[(score > thr) & (t >= ONSET)]
    if not len(hit): return 0, 0, None, 0
    # third outcome: strict, needs a recorded trip time and an earlier alarm
    return 1, int(trip is None or hit[0] < trip), float(hit[0]-ONSET), int(trip is not None and hit[0] < trip)


def run(kind, seed):
    res = {s: {} for s in SETS}
    for held in PROFILES:
        tr = [p for p in PROFILES if p != held]
        A, B, V = [], [], []
        for p in tr:
            for t, (d, trip) in atk[p].items():
                end = trip if trip else 1e9
                if t <= 70 or not SPLIT:
                    A.append(d[(d.t_rel >= ONSET+GRACE) & (d.t_rel < end)])
                (B if t <= 70 else V).append(d[d.t_rel < ONSET])
        B += [soak[i] for i in range(0, 10)]; V += [soak[i] for i in range(10, 20)]
        A, B, V = map(pd.concat, (A, B, V))
        X = pd.concat([A, B]); y = np.r_[np.ones(len(A)), np.zeros(len(B))]
        for s, f in SETS.items():
            m = model(kind, seed).fit(X[f].values, y); sc = lambda d: m.predict_proba(d[f].values)[:, 1]
            thr = float(sc(V).max())
            o = {t: outcome(sc(d), thr, d, trip) for t, (d, trip) in atk[held].items()}
            res[s][held] = dict(o=o, thr=thr,
                fp_pre=sum(bool((sc(d[d.t_rel < ONSET]) > thr).any()) for d, _ in atk[held].values()),
                fp_soak=sum(bool((sc(soak[i]) > thr).any()) for i in range(20, 30)),
                fp_soak_rows=int(sum((sc(soak[i]) > thr).sum() for i in range(20, 30))),
                fp_live=sum(bool((sc(d) > thr).any()) for d in live.values()))
    return res


def rule():
    r = {}
    for p in PROFILES:
        sc = lambda d: (d.x_r-d.level).values
        r[p] = dict(o={t: outcome(sc(d), 5, d, trip) for t, (d, trip) in atk[p].items()}, thr=5,
            fp_pre=sum(bool((sc(d[d.t_rel < ONSET]) > 5).any()) for d, _ in atk[p].values()),
            fp_soak=sum(bool((sc(soak[i]) > 5).any()) for i in range(20, 30)),
            fp_soak_rows=int(sum((sc(soak[i]) > 5).sum() for i in range(20, 30))),
            fp_live=sum(bool((sc(d) > 5).any()) for d in live.values()))
    return r


def paired(a, b):
    """b minus a on 'before trip', pooled over profiles; exact McNemar + trial bootstrap CI."""
    x = np.array([a[p]["o"][t][1] for p in PROFILES for t in range(1, 101)])
    z = np.array([b[p]["o"][t][1] for p in PROFILES for t in range(1, 101)])
    n01, n10 = int(((x == 0) & (z == 1)).sum()), int(((x == 1) & (z == 0)).sum())
    rng = np.random.default_rng(42)
    bs = [(z-x)[np.concatenate([rng.integers(0, 100, 100)+100*k for k in range(3)])].mean() for _ in range(10000)]
    return dict(only_b=n01, only_a=n10, diff=float((z-x).mean()), ci95=[float(v) for v in np.percentile(bs, [2.5, 97.5])],
                mcnemar_p=float(binomtest(n10, n01+n10, .5).pvalue) if n01+n10 else 1.0)


def summ(r):
    out = {}
    for p, v in r.items():
        L = [o[2] for o in v["o"].values() if o[1]]
        k = sum(o[1] for o in v["o"].values())
        out[p] = dict(before_trip=k, strict_before_recorded_trip=sum(o[3] for o in v["o"].values()),
                      trip_time_available=sum(atk[p][t][1] is not None for t in v["o"]), ci95=cp(k, 100), any_time=sum(o[0] for o in v["o"].values()),
                      latency_median=float(np.median(L)) if L else None, latency_p95=float(np.percentile(L, 95)) if L else None,
                      **{q: v[q] for q in ("thr", "fp_pre", "fp_soak", "fp_soak_rows", "fp_live")})
    return out


R = rule(); out = {"rule": summ(R), "models": {}}
for kind, seeds in (("XGB", (42, 1, 7)), ("LR", (42,))):
    for sd in seeds:
        r = run(kind, sd)
        out["models"][f"{kind}_seed{sd}"] = {"O": summ(r["O"]), "O+R": summ(r["O+R"]),
            "channel_effect_O_to_O+R": paired(r["O"], r["O+R"]), "detector_effect_O+R_to_rule": paired(r["O+R"], R)}
json.dump(out, open(args.out, "w"), indent=1)
print(json.dumps(out, indent=1))
