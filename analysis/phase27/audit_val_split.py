#!/usr/bin/env python3
"""
Phase 2.7 step 7 REVIEW follow-up item 1: audit the val split actually used by every script
that reconstructs a model for the item-4 PGD / masking checks, to confirm (empirically, not
just by code inspection) whether they hit the thr=0.5 fallback bug found in the seed=1/7
deep_models.py runs. Only runs the reconstruction + threshold step (not the full attack), for
speed -- a cheap, targeted check.

Outputs: figdata13/deep/review/audit_val_split.{log,json}.
"""
import os, json, importlib.util
import numpy as np

_here = os.path.dirname(__file__)
def _load(mod, fn):
    s = importlib.util.spec_from_file_location(mod, os.path.join(_here, fn))
    m = importlib.util.module_from_spec(s); s.loader.exec_module(m); return m
el = _load("el", "eval_light.py")
e2 = _load("e2", "eval_light2.py")
dm = _load("dm", "deep_models.py")

SEED = 42
FEAT = dm.FEAT
OUT = "figdata13/deep/review"
lines = []
def log(*a):
    s = " ".join(str(x) for x in a); print(s); lines.append(s)


def audit_one(arch, results_path, tag):
    stored = json.load(open(results_path))
    hidden = stored["selection"]["best"]["hidden"]
    el.SEED = SEED; dm.SEED = SEED; np.random.seed(SEED)
    train = el.load_split("figdata12/train")
    # gru_pgd_check.py / gradient_masking_check.py both call dm.make_windows(train) WITHOUT
    # split_tag (bare group ids) -- reproduce that exactly here.
    Xtr_w, ytr_w, gtr_w, atr_w, _ = dm.make_windows(train)
    core_m, val_m, _ = el.stratified_core_val(train, FEAT)
    val_recs = set(train.loc[val_m, "recording"])
    is_val_w = np.isin(gtr_w, list(val_recs))
    Xc, yc = Xtr_w[~is_val_w], ytr_w[~is_val_w]
    Xv, yv = Xtr_w[is_val_w], ytr_w[is_val_w]
    log(f"{tag}: gtr_w sample ids (bare, no split_tag) e.g. {sorted(set(gtr_w))[:2]}")
    log(f"{tag}: val_recs sample (bare) e.g. {sorted(val_recs)[:2]}")
    log(f"{tag}: core windows={len(Xc)} val windows={len(Xv)} (val recs n={len(val_recs)}, "
        f"val benign windows={int((yv==0).sum())})")
    det, aborted, _ = dm.fit_torch(arch, Xc, yc, hidden=hidden, epochs=15, tag=f"audit-{tag}")
    pv_benign = det.proba(Xv)[yv == 0]
    thr5 = e2.threshold_at_fp(pv_benign, 0.05)
    realised_fp = float((pv_benign >= thr5).mean()) if len(pv_benign) else None
    is_fallback = (len(pv_benign) == 0)
    log(f"{tag}: thr5={thr5} | val_benign_n={len(pv_benign)} | realised_val_fp={realised_fp} "
        f"| USED_0.5_FALLBACK={is_fallback}")
    return {"arch": arch, "val_windows": int(len(Xv)), "val_benign_windows": int((yv == 0).sum()),
            "thr5": float(thr5), "val_benign_n": int(len(pv_benign)),
            "realised_val_fp": realised_fp, "used_fallback": bool(is_fallback)}


def main():
    results = {}
    log("===== auditing val split as used by gru_pgd_check.py / gradient_masking_check.py =====")
    results["gru_pgd_check_gru_reconstruction"] = audit_one(
        "gru", "figdata13/deep/gru_results.json", "gru_pgd_check.reconstruct_gru")
    results["gradient_masking_check_cnn_reconstruction"] = audit_one(
        "cnn", "figdata13/deep/cnn_results.json", "gradient_masking_check.cnn_reconstruction")

    both_ok = not results["gru_pgd_check_gru_reconstruction"]["used_fallback"] and \
              not results["gradient_masking_check_cnn_reconstruction"]["used_fallback"]
    log(f"\nVERDICT: {'NEITHER script hit the 0.5 fallback -- the item-4 PGD check and the '
        'gradient_masking_check.py masking verdict (budget sweep / SPSA / transfer) remain '
        'VALID as reported' if both_ok else 'AT LEAST ONE script hit the fallback -- its '
        'results must be marked INVALID and re-run'}")
    results["verdict_both_valid"] = both_ok

    json.dump(results, open(os.path.join(OUT, "audit_val_split.json"), "w"), indent=2)
    with open(os.path.join(OUT, "audit_val_split.log"), "w") as f:
        f.write("\n".join(lines) + "\n")
    log(f"\nwritten to {OUT}/audit_val_split.{{log,json}}")


if __name__ == "__main__":
    main()
