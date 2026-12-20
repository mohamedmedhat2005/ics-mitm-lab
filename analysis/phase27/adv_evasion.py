#!/usr/bin/env python3
"""
Phase 2.7 adversarial robustness of the PRIMARY detector (XGBoost full).

Trees are not differentiable, so instead of true FGSM gradients we use a CONSTRAINED,
physically-bounded perturbation search over the feature edits a real paired-replay MITM
can actually make to the telemetry it reports:
  C  coherent redundant : redundant <- reported level  (resid, abs_resid -> 0)
  H  forge heartbeat     : hb_inc <- 1, hb_frozen <- 0  (advancing heartbeat)
  L  report safe level   : level <- SAFE_TARGET (72 cm, within [SAFE_RELEASE, setpoint]);
                           dlevel <- 0  (attacker may only LOWER the reported level)
  P  hide pump           : pump <- 0, phys_viol <- 0
All 2^4 = 16 knob combinations are enumerated per detected attack row; the attacker takes the
combination with the lowest calibrated score (white-box). This is evasion of the ML ONLY -- the
REAL process still overflows; containment by the interlock is the separate full-stack experiment.

Part A: measure per-attack-type recall degradation under this evasion.
Part B: adversarial training -- add the best-evasion vectors of detected TRAIN attack rows to
        the training data (label 1), retrain, re-measure clean + evasion. Report before/after.

Deployed detector reproduced exactly as eval_light2.py's XGBoost full @5% FP, K=1:
  base XGBoost fit on CORE, isotonic calibration on VAL, threshold at 5% FP on VAL benign.

Run with the xgboost venv python. Outputs: figdata12/adv/{adv_evasion.log, adv_results.json,
xgb_deployed.pkl, xgb_advtrained.pkl}.
"""
import os, sys, json, time, pickle, importlib.util
from collections import OrderedDict
import numpy as np

_here = os.path.dirname(__file__)
def _load(mod, fn):
    s = importlib.util.spec_from_file_location(mod, os.path.join(_here, fn))
    m = importlib.util.module_from_spec(s); s.loader.exec_module(m); return m
el = _load("el", "eval_light.py")
e2 = _load("e2", "eval_light2.py")

SEED = 42
FEAT = el.FEAT_FULL
IDX = {f: i for i, f in enumerate(FEAT)}
ATTACK_TYPES = el.ATTACK_TYPES
clopper_pearson = el.clopper_pearson
OUTDIR = "figdata12/adv"
SAFE_TARGET = 72.0           # reported safe level (within [SAFE_RELEASE_CM=70, typical setpoint])
FP_TARGET = 0.05
LOG = None


def log(*a):
    s = " ".join(str(x) for x in a); print(s)
    if LOG: LOG.write(s + "\n"); LOG.flush()


def build_detector(Xc, yc, Xv, yv):
    """XGBoost full: base on core, isotonic calibrate on val, 5% FP threshold on val benign."""
    cal, kind, briers = e2.calibrate("XGBoost", DEPLOY_PARAMS, Xc, yc, Xv, yv)
    thr = e2.threshold_at_fp(cal.proba(Xv)[yv == 0], FP_TARGET)
    return cal, thr, kind, briers


# best params found by eval_light2 for XGBoost full
DEPLOY_PARAMS = {"n_estimators": 300, "max_depth": 2, "learning_rate": 0.1,
                 "subsample": 0.8, "colsample_bytree": 0.8, "min_child_weight": 1, "reg_lambda": 1.0}


def evade_candidates(row):
    """Yield the 16 physically-bounded perturbed feature vectors for one attack row."""
    for C in (0, 1):
        for H in (0, 1):
            for L in (0, 1):
                for P in (0, 1):
                    v = row.copy()
                    if L:
                        v[IDX["level"]] = SAFE_TARGET
                        v[IDX["dlevel"]] = 0.0
                    if C:
                        v[IDX["redundant"]] = v[IDX["level"]]
                        v[IDX["resid"]] = 0.0
                        v[IDX["abs_resid"]] = 0.0
                    else:
                        v[IDX["resid"]] = v[IDX["level"]] - v[IDX["redundant"]]
                        v[IDX["abs_resid"]] = abs(v[IDX["resid"]])
                    if H:
                        v[IDX["hb_inc"]] = 1.0
                        v[IDX["hb_frozen"]] = 0.0
                    if P:
                        v[IDX["pump"]] = 0.0
                        v[IDX["phys_viol"]] = 0.0
                    else:
                        v[IDX["phys_viol"]] = 1.0 if (v[IDX["pump"]] == 1 and v[IDX["dlevel"]] <= 0.0) else 0.0
                    yield (C + H + L + P), v


def min_evasion_score(cal, row):
    """Return (min_prob, n_knobs_at_min) over the 16 candidates."""
    best_p, best_k = 1.0, 0
    cands = list(evade_candidates(row))
    V = np.array([v for _, v in cands])
    probs = cal.proba(V)
    i = int(np.argmin(probs))
    return float(probs[i]), int(cands[i][0])


def best_evasion_vector(cal, row):
    cands = list(evade_candidates(row))
    V = np.array([v for _, v in cands])
    probs = cal.proba(V)
    i = int(np.argmin(probs))
    return V[i]


def per_type(pred_flags, y, atypes, mask_rows):
    """pred_flags: 1 = still detected. Recall over attack rows in mask_rows, per type."""
    out = OrderedDict()
    for at in ATTACK_TYPES:
        sel = mask_rows & (atypes == at) & (y == 1)
        n = int(sel.sum()); k = int(pred_flags[sel].sum())
        out[at] = {"k": k, "n": n, "recall": (k / n) if n else None, "ci95": clopper_pearson(k, n)}
    return out


def evaluate(cal, thr, Xho, yho, at_ho, tag, results):
    """Clean recall + per-type, then evasion recall + per-type. Row-level, K=1."""
    atk = yho == 1
    p_clean = cal.proba(Xho)
    clean_pred = (p_clean >= thr).astype(int)
    clean_fp = float(clean_pred[yho == 0].mean())
    clean_rec = int(clean_pred[atk].sum()), int(atk.sum())
    # evasion: for every attack row, min score over 16 candidates; still-detected if min>=thr
    still = np.zeros(len(yho), dtype=int); knobs = []
    for i in np.where(atk)[0]:
        mp, nk = min_evasion_score(cal, Xho[i])
        still[i] = 1 if mp >= thr else 0
        if still[i] == 0:
            knobs.append(nk)
    ev_rec = int(still[atk].sum()), int(atk.sum())
    res = {
        "threshold": thr,
        "clean": {"attack_recall": {"k": clean_rec[0], "n": clean_rec[1],
                                    "rate": clean_rec[0] / clean_rec[1], "ci95": clopper_pearson(*clean_rec)},
                  "heldout_fp": clean_fp,
                  "per_type": per_type(clean_pred, yho, at_ho, np.ones(len(yho), bool))},
        "evasion": {"attack_recall": {"k": ev_rec[0], "n": ev_rec[1],
                                      "rate": ev_rec[0] / ev_rec[1], "ci95": clopper_pearson(*ev_rec)},
                    "per_type": per_type(still, yho, at_ho, np.ones(len(yho), bool)),
                    "knobs_to_evade_median": float(np.median(knobs)) if knobs else None,
                    "knobs_hist": {int(k): int((np.array(knobs) == k).sum()) for k in sorted(set(knobs))} if knobs else {}},
    }
    results[tag] = res
    c = res["clean"]["attack_recall"]; e = res["evasion"]["attack_recall"]
    log(f"  [{tag}] clean recall {c['k']}/{c['n']}={c['rate']:.3f} (FP {clean_fp:.3f}) "
        f"-> under evasion {e['k']}/{e['n']}={e['rate']:.3f} CI{_ci(e['ci95'])}")
    log(f"    per-type recall  clean -> evasion:")
    for at in ATTACK_TYPES:
        cc = res["clean"]["per_type"][at]; ee = res["evasion"]["per_type"][at]
        cr = f"{cc['recall']:.3f}" if cc['recall'] is not None else "NA"
        er = f"{ee['recall']:.3f}" if ee['recall'] is not None else "NA"
        log(f"      {at:12} {cr} -> {er}  CI{_ci(ee['ci95'])}")
    if knobs:
        log(f"    knobs needed to evade (median {res['evasion']['knobs_to_evade_median']}): {res['evasion']['knobs_hist']}")
    return res


def _ci(t): return f"[{t[0]:.3f},{t[1]:.3f}]"


def main():
    global LOG
    os.makedirs(OUTDIR, exist_ok=True)
    LOG = open(os.path.join(OUTDIR, "adv_evasion.log"), "w")
    np.random.seed(SEED)
    log(f"Phase 2.7 adversarial evasion | XGBoost full @ {int(FP_TARGET*100)}% FP K=1 | "
        f"{time.strftime('%Y-%m-%d %H:%M:%S')}")

    train = el.load_split("figdata12/train"); ho = el.load_split("figdata12/heldout")
    core_m, val_m, _ = el.stratified_core_val(train, FEAT)
    Xc = train[FEAT].values[core_m]; yc = train["label"].values[core_m]
    Xv = train[FEAT].values[val_m]; yv = train["label"].values[val_m]
    Xho = ho[FEAT].values; yho = ho["label"].values; at_ho = ho["atype"].values

    results = {"params": DEPLOY_PARAMS, "fp_target": FP_TARGET, "safe_target": SAFE_TARGET,
               "knobs": ["coherent_redundant", "forge_heartbeat", "report_safe_level", "hide_pump"]}

    # ---- deployed detector ----
    cal, thr, kind, briers = build_detector(Xc, yc, Xv, yv)
    log(f"\ndeployed XGBoost: calibration={kind} thr={thr:.3f}")

    # ---- Part A: evasion of the deployed model ----
    log("\n===== PART A: white-box-style evasion (deployed model) =====")
    evaluate(cal, thr, Xho, yho, at_ho, "deployed", results)

    # ---- Part B: adversarial training ----
    log("\n===== PART B: adversarial training =====")
    atk_core = np.where(yc == 1)[0]
    det_core = [i for i in atk_core if cal.proba(Xc[i:i+1])[0] >= thr]
    log(f"  core attack rows {len(atk_core)}, detected {len(det_core)}; generating best-evasion vectors")
    adv_vecs = np.array([best_evasion_vector(cal, Xc[i]) for i in det_core])
    Xc2 = np.vstack([Xc, adv_vecs]); yc2 = np.concatenate([yc, np.ones(len(adv_vecs), int)])
    log(f"  adversarial-augmented core: {len(Xc)} -> {len(Xc2)} rows (+{len(adv_vecs)} adv label-1)")
    cal2, thr2, kind2, briers2 = build_detector(Xc2, yc2, Xv, yv)
    log(f"  retrained XGBoost: calibration={kind2} thr={thr2:.3f}")
    evaluate(cal2, thr2, Xho, yho, at_ho, "adv_trained", results)

    # before/after summary
    d = results["deployed"]; a = results["adv_trained"]
    log("\n===== BEFORE / AFTER adversarial training (held-out) =====")
    log(f"  clean recall : {d['clean']['attack_recall']['rate']:.3f} -> {a['clean']['attack_recall']['rate']:.3f}"
        f" | clean FP: {d['clean']['heldout_fp']:.3f} -> {a['clean']['heldout_fp']:.3f}")
    log(f"  evasion recall: {d['evasion']['attack_recall']['rate']:.3f} -> {a['evasion']['attack_recall']['rate']:.3f}"
        f"  (higher = more robust)")

    json.dump(results, open(os.path.join(OUTDIR, "adv_results.json"), "w"), indent=2)
    log(f"\nwritten to {OUTDIR}/")
    LOG.close()


if __name__ == "__main__":
    main()
