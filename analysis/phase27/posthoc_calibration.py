#!/usr/bin/env python3
"""
Phase 2.7 step 7 REVIEW follow-up: post-hoc calibration for the deep models (NO retraining).

For CNN, GRU, LSTM at each of the 3 seeds (42, 1, 7): reconstruct the already-trained model
deterministically (same seed/hidden/epochs as the stored run), fit TWO post-hoc calibrators on
the validation split only (temperature scaling on logits via NLL; isotonic regression on raw
probabilities), pick whichever gives the LOWER validation Brier score, then re-select the
operating threshold TIE-AWARE: scanning descending over the actual achieved calibrated val
scores (not an interpolated quantile), pick the LOWEST (highest-recall) threshold whose
validation benign FP is still <= the target (1% and 5%).

Calibration (temperature scaling, isotonic) is a MONOTONIC transform of the score, so ranking
-- and therefore AUC -- is mathematically unchanged; this is asserted, not just claimed.

Does NOT touch XGBoost (out of scope; XGBoost already has isotonic calibration in its own
pipeline, eval_light2.py, untouched here).

Run with the xgboost venv python. Outputs: figdata13/deep/review/posthoc_calibration.{log,json}.
"""
import os, json, importlib.util
import numpy as np
import torch
from sklearn.isotonic import IsotonicRegression
from sklearn.metrics import roc_auc_score, brier_score_loss

_here = os.path.dirname(__file__)
def _load(mod, fn):
    s = importlib.util.spec_from_file_location(mod, os.path.join(_here, fn))
    m = importlib.util.module_from_spec(s); s.loader.exec_module(m); return m
el = _load("el", "eval_light.py")
e2 = _load("e2", "eval_light2.py")
dm = _load("dm", "deep_models.py")

FEAT = dm.FEAT
OUT = "figdata13/deep/review"
os.makedirs(OUT, exist_ok=True)
FP_TARGETS = [0.01, 0.05]
ARCHS = ["cnn", "gru", "lstm"]
SEEDS = [42, 1, 7]

lines = []
def log(*a):
    s = " ".join(str(x) for x in a); print(s); lines.append(s)


def results_path_for(arch, seed):
    tag = arch if seed == 42 else f"{arch}_seed{seed}"
    return f"figdata13/deep/{tag}_results.json"


def get_logits(det, X):
    det.model.eval()
    with torch.no_grad():
        t = torch.as_tensor(np.asarray(X, dtype=np.float32))
        if t.ndim == 2:
            t = t.unsqueeze(0)
        return det.model(t).numpy().ravel()


def fit_temperature(logits_v, y_v):
    logits_t = torch.tensor(logits_v, dtype=torch.float32)
    y_t = torch.tensor(y_v, dtype=torch.float32)
    T = torch.ones(1, requires_grad=True)
    opt = torch.optim.LBFGS([T], lr=0.05, max_iter=100, line_search_fn="strong_wolfe")
    crit = torch.nn.BCEWithLogitsLoss()

    def closure():
        opt.zero_grad()
        Tc = T.clamp(min=1e-2)
        loss = crit(logits_t / Tc, y_t)
        loss.backward()
        return loss
    opt.step(closure)
    return float(T.clamp(min=1e-2).detach())


def tie_aware_threshold(val_benign, val_attack, target_fp):
    """Scan descending over actual achieved benign score values (not an interpolated
    quantile) -- pick the LOWEST (most permissive / highest-recall) threshold whose
    validation benign FP is still <= target_fp."""
    cands = np.unique(val_benign)[::-1]  # descending
    best_thr, best_fp, best_recall = 1.0 + 1e-6, 0.0, 0.0
    for thr in cands:
        fp = float((val_benign >= thr).mean())
        if fp <= target_fp:
            best_thr = float(thr)
            best_fp = fp
            best_recall = float((val_attack >= thr).mean()) if len(val_attack) else None
        else:
            break
    return best_thr, best_fp, best_recall


def reconstruct(arch, seed, stored):
    hidden = stored["selection"]["best"]["hidden"]
    el.SEED = seed; dm.SEED = seed; np.random.seed(seed)
    train = el.load_split("figdata12/train"); ho = el.load_split("figdata12/heldout")
    if seed == 42:
        Xtr_w, ytr_w, gtr_w, atr_w, _ = dm.make_windows(train)
        Xho_w, yho_w, gho_w, aho_w, _ = dm.make_windows(ho)
        val_recs_fn = lambda vr: set(vr)
    else:
        Xtr_w, ytr_w, gtr_w, atr_w, _ = dm.make_windows(train, split_tag="train")
        Xho_w, yho_w, gho_w, aho_w, _ = dm.make_windows(ho, split_tag="heldout")
        val_recs_fn = lambda vr: {f"train_{r}" for r in vr}
    core_m, val_m, _ = el.stratified_core_val(train, FEAT)
    val_recs = set(train.loc[val_m, "recording"])
    is_val_w = np.isin(gtr_w, list(val_recs_fn(val_recs)))
    Xc, yc = Xtr_w[~is_val_w], ytr_w[~is_val_w]
    Xv, yv = Xtr_w[is_val_w], ytr_w[is_val_w]
    det, aborted, _ = dm.fit_torch(arch, Xc, yc, hidden=hidden, epochs=15, tag=f"recal-{arch}-{seed}")
    p_ho = det.proba(Xho_w)
    recon_auc = float(roc_auc_score(yho_w, p_ho)) if len(set(yho_w)) > 1 else None
    match = recon_auc is not None and abs(recon_auc - stored["heldout_auc"]) < 1e-3
    return det, Xv, yv, Xho_w, yho_w, aho_w, match, recon_auc


def process_one(arch, seed):
    rp = results_path_for(arch, seed)
    stored = json.load(open(rp))
    log(f"\n--- {arch} seed={seed} ---")
    det, Xv, yv, Xho, yho, aho, match, recon_auc = reconstruct(arch, seed, stored)
    log(f"determinism: reconstructed held-out AUC={recon_auc} vs stored={stored['heldout_auc']} "
        f"-> {'MATCH' if match else 'MISMATCH -- skipping calibration for this run'}")
    if not match:
        return {"arch": arch, "seed": seed, "determinism_match": False}

    logits_v = get_logits(det, Xv); logits_ho = get_logits(det, Xho)
    p_v_raw = 1 / (1 + np.exp(-logits_v)); p_ho_raw = 1 / (1 + np.exp(-logits_ho))
    auc_before = float(roc_auc_score(yho, p_ho_raw)) if len(set(yho)) > 1 else None

    # temperature scaling
    T = fit_temperature(logits_v, yv)
    p_v_temp = 1 / (1 + np.exp(-logits_v / T)); p_ho_temp = 1 / (1 + np.exp(-logits_ho / T))
    brier_v_temp = float(brier_score_loss(yv, p_v_temp))

    # isotonic
    iso = IsotonicRegression(out_of_bounds="clip").fit(p_v_raw, yv)
    p_v_iso = iso.predict(p_v_raw); p_ho_iso = iso.predict(p_ho_raw)
    brier_v_iso = float(brier_score_loss(yv, p_v_iso))

    brier_v_raw = float(brier_score_loss(yv, p_v_raw))
    log(f"val Brier: raw={brier_v_raw:.4f} temp(T={T:.3f})={brier_v_temp:.4f} isotonic={brier_v_iso:.4f}")

    if brier_v_temp <= brier_v_iso:
        chosen, p_v_cal, p_ho_cal, brier_v_cal = "temperature", p_v_temp, p_ho_temp, brier_v_temp
    else:
        chosen, p_v_cal, p_ho_cal, brier_v_cal = "isotonic", p_v_iso, p_ho_iso, brier_v_iso
    log(f"chosen by lowest val Brier: {chosen}")

    auc_after = float(roc_auc_score(yho, p_ho_cal)) if len(set(yho)) > 1 else None
    auc_unchanged = auc_before is not None and auc_after is not None and abs(auc_before - auc_after) < 1e-9
    log(f"AUC before={auc_before} after={auc_after} unchanged={auc_unchanged} "
        f"(calibration is monotonic -> ranking/AUC must be identical; {'confirmed' if auc_unchanged else 'VIOLATED -- investigate'})")

    brier_ho_raw = float(brier_score_loss(yho, p_ho_raw))
    brier_ho_cal = float(brier_score_loss(yho, p_ho_cal))

    out = {"arch": arch, "seed": seed, "determinism_match": True,
           "auc_before": auc_before, "auc_after": auc_after, "auc_unchanged": auc_unchanged,
           "chosen_calibration": chosen, "temperature": T,
           "val_brier_raw": brier_v_raw, "val_brier_temp": brier_v_temp, "val_brier_isotonic": brier_v_iso,
           "val_brier_chosen": brier_v_cal,
           "heldout_brier_raw": brier_ho_raw, "heldout_brier_chosen": brier_ho_cal,
           "targets": {}}

    val_attack_raw = p_v_raw[yv == 1]; val_benign_raw = p_v_raw[yv == 0]
    val_attack_cal = p_v_cal[yv == 1]; val_benign_cal = p_v_cal[yv == 0]
    ho_benign_mask = yho == 0; ho_attack_mask = yho == 1

    for fp_target in FP_TARGETS:
        key = f"fp{int(fp_target*100)}"
        # BEFORE (raw, quantile threshold -- same convention as the original pipeline)
        thr_before = e2.threshold_at_fp(val_benign_raw, fp_target)
        realised_val_fp_before = float((val_benign_raw >= thr_before).mean())
        ho_fp_before = float((p_ho_raw[ho_benign_mask] >= thr_before).mean())
        ho_recall_before = float((p_ho_raw[ho_attack_mask] >= thr_before).mean())

        # AFTER (chosen calibration, tie-aware threshold)
        thr_after, realised_val_fp_after, _ = tie_aware_threshold(val_benign_cal, val_attack_cal, fp_target)
        ho_fp_after = float((p_ho_cal[ho_benign_mask] >= thr_after).mean())
        ho_recall_after = float((p_ho_cal[ho_attack_mask] >= thr_after).mean())

        log(f"  [{key}] BEFORE: thr={thr_before:.4f} val_fp={realised_val_fp_before:.4f} "
            f"held-out_fp={ho_fp_before:.4f} held-out_recall={ho_recall_before:.4f}")
        log(f"  [{key}] AFTER ({chosen}, tie-aware): thr={thr_after:.4f} val_fp={realised_val_fp_after:.4f} "
            f"held-out_fp={ho_fp_after:.4f} held-out_recall={ho_recall_after:.4f}")

        out["targets"][key] = {
            "target_fp": fp_target,
            "before": {"threshold": float(thr_before), "val_fp": realised_val_fp_before,
                       "heldout_fp": ho_fp_before, "heldout_recall": ho_recall_before},
            "after": {"threshold": float(thr_after), "val_fp": realised_val_fp_after,
                      "heldout_fp": ho_fp_after, "heldout_recall": ho_recall_after},
        }
    return out


def main():
    all_results = []
    for arch in ARCHS:
        for seed in SEEDS:
            all_results.append(process_one(arch, seed))

    json.dump(all_results, open(os.path.join(OUT, "posthoc_calibration.json"), "w"), indent=2)
    with open(os.path.join(OUT, "posthoc_calibration.log"), "w") as f:
        f.write("\n".join(lines) + "\n")
    log(f"\nwritten to {OUT}/posthoc_calibration.{{log,json}}")


if __name__ == "__main__":
    main()
