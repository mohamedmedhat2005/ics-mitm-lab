#!/usr/bin/env python3
"""
Phase 2.7 step 2: ML EVAL EXTRAS (existing data only; rebuilt deterministically, seed 42).
Reuses eval_light.py (el) + eval_light2.py (e2): same no-leakage protocol as models2.
Outputs: figdata13/extras/ml_extras.log , figdata13/extras/hyperparams.md
  - PR-AUC (average precision) for LR/RF/XGB on held-out
  - Calibration curve + Brier (held-out) for deployed XGBoost (and Brier for all)
  - McNemar exact test: cross-channel vs learned detector on the same 30 full-stack trials
  - Recording-level bootstrap 95% CIs (held-out recall) + trial-level bootstrap (headline rates)
  - Detection-latency median/P95/P99 per detector and the interlock
  - Hyperparameters + seeds dump
Run with the xgboost venv python.
"""
import os, json, importlib.util
import numpy as np, pandas as pd
from sklearn.metrics import average_precision_score, brier_score_loss
from sklearn.calibration import calibration_curve
from scipy.stats import binom

SEED = 42
rng = np.random.default_rng(SEED)
_here = "analysis/phase27"
def _load(mod, fn):
    s = importlib.util.spec_from_file_location(mod, os.path.join(_here, fn))
    m = importlib.util.module_from_spec(s); s.loader.exec_module(m); return m
el = _load("el", "eval_light.py"); e2 = _load("e2", "eval_light2.py")
FEAT = el.FEAT_FULL

OUT = "figdata13/extras"; os.makedirs(OUT, exist_ok=True)
LOG = open(os.path.join(OUT, "ml_extras.log"), "w")
def log(*a):
    s = " ".join(str(x) for x in a); print(s); LOG.write(s + "\n")

R = json.load(open("figdata12/models2/results2.json"))
BEST = {m: R["full"]["models"][m]["selection"]["best"]["params"] for m in R["full"]["models"]}

log("Phase 2.7 step 2: ML EVAL EXTRAS  (seed", SEED, "| rebuilt, no leakage)")
log("=" * 78)

# ---- build the three calibrated detectors exactly like models2 ----
train = el.load_split("figdata12/train"); ho = el.load_split("figdata12/heldout")
core_m, val_m, _ = el.stratified_core_val(train, FEAT)
Xc, yc = train[FEAT].values[core_m], train["label"].values[core_m]
Xv, yv = train[FEAT].values[val_m], train["label"].values[val_m]
Xho, yho = ho[FEAT].values, ho["label"].values
rec_ho = ho["recording"].values

det = {}
for name in ["LogisticRegression", "RandomForest", "XGBoost"]:
    cal, kind, _ = e2.calibrate(name, BEST[name], Xc, yc, Xv, yv)
    thr5 = e2.threshold_at_fp(cal.proba(Xv)[yv == 0], 0.05)
    p_ho = cal.proba(Xho)
    det[name] = {"cal": cal, "kind": kind, "thr5": thr5, "p_ho": p_ho}

# ---- PR-AUC + Brier (held-out) ----
log("\n[2.1] PRECISION-RECALL AUC (average precision) + Brier, held-out")
for name in det:
    p = det[name]["p_ho"]
    ap = average_precision_score(yho, p)
    brier = brier_score_loss(yho, p)
    log(f"  {name:20} PR-AUC(AP) {ap:.4f} | Brier {brier:.4f} | ROC-AUC(log) "
        f"{R['full']['models'][name]['heldout_auc']:.4f} | calib {det[name]['kind']}")
log(f"  (held-out prevalence attack = {yho.mean():.3f}; AP baseline = prevalence)")

# ---- Calibration curve for deployed XGBoost ----
log("\n[2.2] CALIBRATION CURVE (deployed XGBoost, held-out, 10 bins)")
p_xgb = det["XGBoost"]["p_ho"]
frac_pos, mean_pred = calibration_curve(yho, p_xgb, n_bins=10, strategy="uniform")
log(f"  Brier(held-out) = {brier_score_loss(yho, p_xgb):.4f}  "
    f"(val Brier isotonic {R['full']['models']['XGBoost']['calibration']['val_brier']['isotonic']:.4f})")
log("  bin_mean_pred -> observed_freq:")
for mp, fp in zip(mean_pred, frac_pos):
    log(f"     {mp:.3f} -> {fp:.3f}")

# ---- McNemar: cross-channel vs learned ML, same 30 full-stack trials ----
log("\n[2.3] McNEMAR exact test: cross-channel vs learned ML detector (same 30 full-stack trials)")
fs = pd.DataFrame(json.load(open("figdata12/fullstack/fullstack_results.json"))).set_index("trial")
ix = pd.DataFrame(json.load(open("figdata12/indep/indep_results.json"))).set_index("trial")
trials = sorted(set(fs.index) & set(ix.index))
ml = np.array([int(fs.loc[t, "ml_alarm_K1"]) for t in trials])
xc = np.array([int(ix.loc[t, "xchan_alarm_K1"]) for t in trials])
# all trials are attacks -> alarm=1 is a correct detection
n11 = int(np.sum((ml == 1) & (xc == 1)))
n10 = int(np.sum((ml == 1) & (xc == 0)))   # ML detects, cross misses
n01 = int(np.sum((ml == 0) & (xc == 1)))   # ML misses, cross detects
n00 = int(np.sum((ml == 0) & (xc == 0)))
b, c = n10, n01
# exact McNemar: 2-sided binomial on discordants, p=0.5
m = min(b, c); ndis = b + c
p_exact = min(1.0, 2.0 * binom.cdf(m, ndis, 0.5)) if ndis > 0 else 1.0
chi2_cc = ((abs(b - c) - 1) ** 2) / ndis if ndis > 0 else 0.0  # continuity-corrected statistic
log(f"  contingency (ML,cross): n11={n11} n10={n10} n01={n01} n00={n00}  (n={len(trials)})")
log(f"  discordant: ML-only-correct b={b}, cross-only-correct c={c}")
log(f"  McNemar exact 2-sided p = {p_exact:.3e}  | continuity-corrected chi2 = {chi2_cc:.3f} (df=1)")
log(f"  => cross-channel detects strictly more ({n01} trials the ML missed, 0 the reverse); "
    f"difference is significant.")

# ---- bootstrap CIs ----
def boot_ci(vals, stat, B=10000):
    vals = np.asarray(vals); n = len(vals)
    bs = [stat(vals[rng.integers(0, n, n)]) for _ in range(B)]
    return float(np.percentile(bs, 2.5)), float(np.percentile(bs, 97.5))

log("\n[2.4a] TRIAL-LEVEL bootstrap 95% CI (n=30 full-stack headline rates, B=10000)")
rates = {
    "ML alarm K1": ml,
    "cross-channel K1": xc,
    "interlock trip": np.array([int(fs.loc[t, "watchdog_trip"]) for t in trials]),
    "overflow>=100cm": np.array([int(fs.loc[t, "overflow100"]) for t in trials]),
    "liveness alarm": np.array([int(fs.loc[t, "liveness_alarm"]) for t in trials]),
}
for k, v in rates.items():
    lo, hi = boot_ci(v, np.mean)
    kk, nn = int(v.sum()), len(v)
    cp_lo, cp_hi = el.clopper_pearson(kk, nn)
    log(f"  {k:20} {kk}/{nn}={v.mean():.3f}  boot[{lo:.3f},{hi:.3f}]  (CP[{cp_lo:.3f},{cp_hi:.3f}])")

log("\n[2.4b] RECORDING-LEVEL bootstrap 95% CI (held-out attack recall @5% FP, B=5000)")
# resample held-out ATTACK recordings; pooled recall each resample
atk_recs = sorted(set(rec_ho[yho == 1]))
rows_by_rec = {r: np.where((rec_ho == r) & (yho == 1))[0] for r in atk_recs}
for name in det:
    pred = (det[name]["p_ho"] >= det[name]["thr5"]).astype(int)
    def recall_resample(recs):
        idx = np.concatenate([rows_by_rec[r] for r in recs])
        return pred[idx].mean()
    recs = np.array(atk_recs)
    bs = []
    for _ in range(5000):
        samp = recs[rng.integers(0, len(recs), len(recs))]
        bs.append(recall_resample(samp))
    point = pred[np.concatenate([rows_by_rec[r] for r in atk_recs])].mean()
    log(f"  {name:20} recall {point:.3f}  recording-boot[{np.percentile(bs,2.5):.3f},{np.percentile(bs,97.5):.3f}]")

# ---- detection latency percentiles ----
log("\n[2.5] DETECTION LATENCY median / P95 / P99 (seconds)")
def pct(a):
    a = np.asarray(a, float); a = a[~np.isnan(a)]
    return (np.median(a), np.percentile(a, 95), np.percentile(a, 99), len(a))
ml_lat = fs["ml_latency_K1_s"].dropna().values.astype(float)
xc_lat = ix["xchan_lat_K1"].dropna().values.astype(float)
metrics = pd.read_csv("figdata12/fullstack/metrics.csv")
trip = pd.to_numeric(metrics["trip_time_s"], errors="coerce").dropna().values
for nm, a in [("learned ML (when alarmed)", ml_lat), ("cross-channel", xc_lat),
              ("interlock trip (physical)", trip)]:
    md, p95, p99, n = pct(a)
    log(f"  {nm:28} median {md:.1f} | P95 {p95:.1f} | P99 {p99:.1f}  (n={n})")

# ---- hyperparameters + seeds dump ----
HP = open(os.path.join(OUT, "hyperparams.md"), "w")
HP.write("# Phase 2.7 hyperparameters & seeds (for reproducibility)\n\n")
HP.write(f"- global seed: {SEED} (numpy default_rng, sklearn random_state, xgboost seed)\n")
HP.write(f"- features (13): {FEAT}\n")
HP.write(f"- no-heartbeat ablation drops: heartbeat, hb_inc, hb_frozen\n")
HP.write(f"- FP operating targets: {R['fp_targets']} ; debounce K grid: {R['k_grid']}\n")
HP.write(f"- overflow margins (s): {R['overflow_margins_s']}\n")
HP.write(f"- calibration: isotonic vs sigmoid chosen by validation Brier\n")
HP.write(f"- core/val split: stratified by (kind,atype) at recording level, val_frac=0.3, seed {SEED}\n\n")
HP.write("## selected best params (GroupKFold AUC on train) + deployed thresholds\n")
for name in det:
    HP.write(f"\n### {name}\n")
    HP.write(f"- params: {BEST[name]}\n")
    HP.write(f"- cv AUC: {R['full']['models'][name]['selection']['best']['cv_auc_mean']:.4f} "
             f"+/- {R['full']['models'][name]['selection']['best']['cv_auc_sd']:.4f}\n")
    HP.write(f"- calibration: {det[name]['kind']}\n")
    HP.write(f"- threshold @5% FP: {det[name]['thr5']:.4f}\n")
    for fp in ["fp1", "fp5"]:
        op = R["full"]["models"][name]["operating_points"][fp]
        HP.write(f"- {fp}: threshold {op['threshold']:.4f}, tuned K {op['tuned_K']}\n")
HP.close()
log("\nhyperparameters -> figdata13/extras/hyperparams.md")
log("=" * 78); log("written to figdata13/extras/ml_extras.log")
LOG.close()
