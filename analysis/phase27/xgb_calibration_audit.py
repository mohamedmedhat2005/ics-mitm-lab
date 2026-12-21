#!/usr/bin/env python3
"""
Phase 2.7 step 7 REVIEW follow-up: does the isotonic out_of_bounds="clip" edge-clipping
effect (found to change held-out AUC for the deep models, 9/9 cases) also affect the
DEPLOYED XGBoost detector, whose headline paper numbers (held-out AUC, recall@1%/5% FP,
confusion counts) were computed from `cal.proba(Xho)` -- i.e. the CALIBRATED score, per
eval_light2.py's main() (`p_ho = cal.proba(Xho)`; line ~266) -- not the raw base-model score?

Reconstructs XGBoost deterministically with the same deployed params/seed, refits the same
core/val/calibrate pipeline as eval_light2.py (NOT make_windows/split_tag -- this script's
val split, like eval_light2.py's, is row-level and was already confirmed unaffected by the
deep-learning group-ID bug in figdata13/deep/review/paper_numbers_audit.md), and compares
RAW vs ISOTONIC-CALIBRATED held-out AUC, Brier, recall@1%/5% FP, and confusion counts.

Run with the xgboost venv python. Outputs: figdata13/deep/review/xgb_calibration_audit.{log,json}.
"""
import os, json, importlib.util
import numpy as np

_here = os.path.dirname(__file__)
def _load(mod, fn):
    s = importlib.util.spec_from_file_location(mod, os.path.join(_here, fn))
    m = importlib.util.module_from_spec(s); s.loader.exec_module(m); return m
el = _load("el", "eval_light.py")
e2 = _load("e2", "eval_light2.py")

from sklearn.metrics import roc_auc_score, brier_score_loss, confusion_matrix

SEED = 42
FEAT = el.FEAT_FULL
OUT = "figdata13/deep/review"
os.makedirs(OUT, exist_ok=True)
FP_TARGETS = [0.01, 0.05]
DEPLOY_PARAMS = {"n_estimators": 300, "max_depth": 2, "learning_rate": 0.1,
                 "subsample": 0.8, "colsample_bytree": 0.8, "min_child_weight": 1, "reg_lambda": 1.0}

lines = []
def log(*a):
    s = " ".join(str(x) for x in a); print(s); lines.append(s)


def main():
    el.SEED = SEED
    train = el.load_split("figdata12/train"); ho = el.load_split("figdata12/heldout")
    core_m, val_m, _ = el.stratified_core_val(train, FEAT)
    Xc, yc = train[FEAT].values[core_m], train["label"].values[core_m]
    Xv, yv = train[FEAT].values[val_m], train["label"].values[val_m]
    Xho, yho = ho[FEAT].values, ho["label"].values

    log("reconstructing XGBoost (deployed params, seed=42) -- row-level split, NOT subject "
        "to the group-ID windowing bug (already confirmed in paper_numbers_audit.md)")
    cal, kind, briers = e2.calibrate("XGBoost", DEPLOY_PARAMS, Xc, yc, Xv, yv)
    log(f"calibration chosen: {kind} (val briers: {briers})")

    stored = json.load(open("figdata12/models2/results2.json"))
    stored_xgb = stored["full"]["models"]["XGBoost"]
    stored_auc = stored_xgb["heldout_auc"]

    p_ho_raw = cal.base.predict_proba(Xho)[:, 1]
    p_ho_cal = cal.proba(Xho)
    p_v_raw = cal.base.predict_proba(Xv)[:, 1]
    p_v_cal = cal.proba(Xv)

    auc_raw = float(roc_auc_score(yho, p_ho_raw))
    auc_cal = float(roc_auc_score(yho, p_ho_cal))
    recon_matches_stored = abs(auc_cal - stored_auc) < 1e-3
    log(f"determinism: reconstructed CALIBRATED held-out AUC={auc_cal} vs stored={stored_auc} "
        f"-> {'MATCH' if recon_matches_stored else 'MISMATCH'} (the stored/paper number IS the calibrated one)")

    auc_unchanged = abs(auc_raw - auc_cal) < 1e-9
    log(f"held-out AUC: raw={auc_raw:.6f} calibrated={auc_cal:.6f} unchanged={auc_unchanged} "
        f"({'calibration did NOT change ranking here' if auc_unchanged else 'calibration DID change ranking -- same edge-clipping risk as the deep models'})")

    brier_v_raw = float(brier_score_loss(yv, p_v_raw))
    brier_v_cal = float(brier_score_loss(yv, p_v_cal))
    brier_ho_raw = float(brier_score_loss(yho, p_ho_raw))
    brier_ho_cal = float(brier_score_loss(yho, p_ho_cal))
    log(f"val Brier: raw={brier_v_raw:.4f} calibrated={brier_v_cal:.4f}")
    log(f"held-out Brier: raw={brier_ho_raw:.4f} calibrated={brier_ho_cal:.4f} "
        f"({'calibration HELPS held-out Brier' if brier_ho_cal < brier_ho_raw else 'calibration HURTS held-out Brier'})")

    # out-of-range check: how many held-out raw scores fall outside the val raw-score range?
    v_lo, v_hi = float(p_v_raw.min()), float(p_v_raw.max())
    out_of_range = int(((p_ho_raw < v_lo) | (p_ho_raw > v_hi)).sum())
    log(f"val raw-score range: [{v_lo:.4f}, {v_hi:.4f}] | held-out points outside this range: "
        f"{out_of_range}/{len(p_ho_raw)} ({100*out_of_range/len(p_ho_raw):.2f}%) -- these are "
        f"clipped to the isotonic boundary value, the mechanism identified for the deep models")

    results = {"calibration_kind": kind, "val_briers": briers,
               "heldout_auc_raw": auc_raw, "heldout_auc_calibrated": auc_cal,
               "heldout_auc_unchanged": auc_unchanged, "stored_heldout_auc": stored_auc,
               "determinism_match": recon_matches_stored,
               "val_brier_raw": brier_v_raw, "val_brier_calibrated": brier_v_cal,
               "heldout_brier_raw": brier_ho_raw, "heldout_brier_calibrated": brier_ho_cal,
               "val_raw_score_range": [v_lo, v_hi],
               "heldout_points_out_of_val_range": out_of_range,
               "heldout_n": len(p_ho_raw),
               "targets": {}}

    for fp in FP_TARGETS:
        key = f"fp{int(fp*100)}"
        thr_raw = e2.threshold_at_fp(p_v_raw[yv == 0], fp)
        thr_cal = e2.threshold_at_fp(p_v_cal[yv == 0], fp)
        pred_raw = (p_ho_raw >= thr_raw).astype(int)
        pred_cal = (p_ho_cal >= thr_cal).astype(int)
        cm_raw = confusion_matrix(yho, pred_raw, labels=[0, 1]).tolist()
        cm_cal = confusion_matrix(yho, pred_cal, labels=[0, 1]).tolist()
        recall_raw = float(pred_raw[yho == 1].mean())
        recall_cal = float(pred_cal[yho == 1].mean())
        fp_rate_raw = float(pred_raw[yho == 0].mean())
        fp_rate_cal = float(pred_cal[yho == 0].mean())
        log(f"[{key}] RAW:        thr={thr_raw:.4f} held-out_fp={fp_rate_raw:.4f} recall={recall_raw:.4f} "
            f"confusion(TN,FP,FN,TP)={cm_raw[0][0]},{cm_raw[0][1]},{cm_raw[1][0]},{cm_raw[1][1]}")
        log(f"[{key}] CALIBRATED: thr={thr_cal:.4f} held-out_fp={fp_rate_cal:.4f} recall={recall_cal:.4f} "
            f"confusion(TN,FP,FN,TP)={cm_cal[0][0]},{cm_cal[0][1]},{cm_cal[1][0]},{cm_cal[1][1]}")
        results["targets"][key] = {
            "raw": {"threshold": float(thr_raw), "heldout_fp": fp_rate_raw, "recall": recall_raw, "confusion": cm_raw},
            "calibrated": {"threshold": float(thr_cal), "heldout_fp": fp_rate_cal, "recall": recall_cal, "confusion": cm_cal},
        }

    json.dump(results, open(os.path.join(OUT, "xgb_calibration_audit.json"), "w"), indent=2)
    with open(os.path.join(OUT, "xgb_calibration_audit.log"), "w") as f:
        f.write("\n".join(lines) + "\n")
    log(f"\nwritten to {OUT}/xgb_calibration_audit.{{log,json}}")


if __name__ == "__main__":
    main()
