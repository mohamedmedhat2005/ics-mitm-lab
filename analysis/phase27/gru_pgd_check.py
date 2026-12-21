#!/usr/bin/env python3
"""
Phase 2.7 step 7 REVIEW item 4: GRU evasion sanity check.

The ORIGINAL evasion attack (Part-A method, reused for all three deep models) is an
EXHAUSTIVE search over 16 discrete, physically-bounded knob combinations (coherent redundant
C, forge heartbeat H, report safe level L, hide pump P) -- NOT an iterative/gradient optimizer.
It therefore has no "iteration cap" to raise and cannot "run out of budget": every window's
true minimum over that 16-point discrete feasible set is found every time, deterministically.
It IS white-box: min_evasion_score_window() calls det.proba() directly on the SAME trained
GRU object used for detection -- confirmed by inspection of deep_models.py (no surrogate /
transfer is involved).

This script answers the real question the request was getting at: can a STRONGER, more
flexible white-box attacker (gradient-based PGD over a continuous relaxation of the level and
heartbeat-rate "knobs", combined with the C/P binary choices, 5 random restarts x 50 iterations
each = 250 gradient steps per window, vs the 16-point discrete search) still evade the GRU on
the low_slow / noise_match attack types where the discrete attack partially failed?

Procedure:
  1. Reconstruct the GRU exactly (same seed=42, same hidden=16, same core/val split) and verify
     its held-out AUC matches the stored figdata13/deep/gru_results.json value (determinism
     check -- if it doesn't match, the comparison below is not valid and is reported as such).
  2. Among low_slow / noise_match attack windows the GRU detects at baseline (pred>=thr5),
     run PGD (continuous level + heartbeat-rate offset, combined with the discrete C/P choices)
     with 5 random restarts x 50 iterations, uniformly applied across the window (sustained
     MITM). Log per-window whether ANY restart drove the score below thr5 ("evaded") or whether
     every restart exhausted its iteration budget without doing so ("hit budget").
  3. Report low_slow / noise_match recall BEFORE (same baseline-conditioned discrete attack
     number as in gru_results.json) and AFTER this stronger attack.

Run with the xgboost venv python (needs torch, CPU-only).
Outputs: figdata13/deep/review/gru_pgd_check.{log,json}.
"""
import os, json, importlib.util
import numpy as np
import torch

_here = os.path.dirname(__file__)
def _load(mod, fn):
    s = importlib.util.spec_from_file_location(mod, os.path.join(_here, fn))
    m = importlib.util.module_from_spec(s); s.loader.exec_module(m); return m
el = _load("el", "eval_light.py")
e2 = _load("e2", "eval_light2.py")
dm = _load("dm", "deep_models.py")

FEAT = dm.FEAT
IDX = dm.IDX
W = dm.W
OUT = "figdata13/deep/review"
os.makedirs(OUT, exist_ok=True)
SEED = 42
RESTARTS = 5
ITERS = 50
LR = 0.5

lines = []
def log(*a):
    s = " ".join(str(x) for x in a); print(s); lines.append(s)


def reconstruct_gru():
    """Rebuild train/heldout windows and refit the GRU exactly as deep_models.py's main()
    does, using the hidden size stored in gru_results.json's selection."""
    stored = json.load(open("figdata13/deep/gru_results.json"))
    hidden = stored["selection"]["best"]["hidden"]
    el.SEED = SEED
    dm.SEED = SEED
    np.random.seed(SEED)
    train = el.load_split("figdata12/train"); ho = el.load_split("figdata12/heldout")
    Xtr_w, ytr_w, gtr_w, atr_w, _ = dm.make_windows(train)
    Xho_w, yho_w, gho_w, aho_w, _ = dm.make_windows(ho)
    core_m, val_m, _ = el.stratified_core_val(train, FEAT)
    val_recs = set(train.loc[val_m, "recording"])
    is_val_w = np.isin(gtr_w, list(val_recs))
    Xc, yc = Xtr_w[~is_val_w], ytr_w[~is_val_w]
    Xv, yv = Xtr_w[is_val_w], ytr_w[is_val_w]
    log(f"val-split audit (review follow-up): val windows={len(Xv)} (val recs n={len(val_recs)}, "
        f"gtr_w uses BARE ids here, matching bare val_recs -- NOT the prefixed convention used "
        f"in deep_models.py main(), so this script is NOT subject to that bug by construction)")
    if len(Xv) == 0 or (yv == 0).sum() == 0:
        raise RuntimeError(f"val split produced {len(Xv)} windows ({(yv==0).sum()} benign) -- "
                            f"cannot compute a real threshold; refusing the silent 0.5 fallback")
    det, aborted, _ = dm.fit_torch("gru", Xc, yc, hidden=hidden, epochs=15, tag="reconstruct",
                                    ram_guard=True)
    pv_benign = det.proba(Xv)[yv == 0]
    thr5 = e2.threshold_at_fp(pv_benign, 0.05)
    realised_val_fp = float((pv_benign >= thr5).mean())
    log(f"threshold audit: thr5={thr5} | val benign windows n={len(pv_benign)} | "
        f"realised val FP rate at thr5={realised_val_fp:.4f} (target 0.05)")
    p_ho = det.proba(Xho_w)
    from sklearn.metrics import roc_auc_score
    recon_auc = float(roc_auc_score(yho_w, p_ho)) if len(set(yho_w)) > 1 else None
    stored_auc = stored["heldout_auc"]
    match = (recon_auc is not None and abs(recon_auc - stored_auc) < 1e-3)
    log(f"determinism check: reconstructed held-out AUC={recon_auc} vs stored={stored_auc} "
        f"-> {'MATCH' if match else 'MISMATCH -- results below are NOT validated against the original run'} "
        f"(NOTE: this AUC check is threshold-independent and would NOT have caught the thr=0.5 "
        f"fallback bug found in the seed=1/7 runs -- the val-split audit line above is what rules "
        f"it out here)")
    return det, thr5, Xho_w, yho_w, aho_w, match


def pgd_attack(det, window, thr, restarts=None, iters=None, level_bounds=None, hb_bounds=None):
    """window: (W,F) numpy. Continuous PGD over level + heartbeat-rate offset (uniformly
    applied to every row), combined with the 2 binary knobs C (coherent redundant) and
    P (hide pump); L (report-safe-level) and H (forge-heartbeat) are now CONTINUOUS instead
    of the discrete {0,1} of the original attack. RESTARTS x ITERS gradient steps, projected
    back into physically-bounded ranges each step. Returns (min_prob, hit_budget:bool, margin).

    level_bounds/hb_bounds: optional (lo, hi) overrides for a budget sweep (review follow-up);
    default to the PHYSICAL bounds used in the original check (level in [70, level0], hb in
    [0, 2])."""
    RESTARTS_ = restarts if restarts is not None else RESTARTS
    ITERS_ = iters if iters is not None else ITERS
    best_prob = 1.0
    hit_budget_all = True
    init_logits, final_logits = [], []
    level0 = float(window[-1, IDX["level"]])
    # physical bounds: attacker may only report a level in [SAFE_RELEASE=70, level0] (can lower
    # the reported level, same direction as the original L knob, but any amount in that range,
    # not just the fixed SAFE_TARGET=72); heartbeat-rate offset in [0, 2] increments/tick (can
    # only make the heartbeat advance faster or normally, not go backwards).
    lo_level, hi_level = level_bounds if level_bounds is not None else (70.0, level0)
    lo_hb, hi_hb = hb_bounds if hb_bounds is not None else (0.0, 2.0)
    for C in (0, 1):
        for P in (0, 1):
            for restart in range(RESTARTS_):
                rng = np.random.default_rng(SEED * 1000 + restart)
                level_t = torch.tensor(rng.uniform(lo_level, hi_level), requires_grad=True)
                hb_t = torch.tensor(rng.uniform(lo_hb, hi_hb), requires_grad=True)
                opt = torch.optim.Adam([level_t, hb_t], lr=LR)
                evaded_this_restart = False
                logit_val = None
                for it in range(ITERS_):
                    opt.zero_grad()
                    w2 = window.copy()
                    rows = []
                    for t in range(w2.shape[0]):
                        base = torch.tensor(w2[t], dtype=torch.float32)  # fresh constant each iter
                        if C:
                            redundant_v = level_t
                            resid_v = torch.tensor(0.0)
                            abs_resid_v = torch.tensor(0.0)
                        else:
                            redundant_v = base[IDX["redundant"]]
                            resid_v = level_t - redundant_v
                            abs_resid_v = torch.abs(resid_v)
                        pump_v = torch.tensor(0.0) if P else base[IDX["pump"]]
                        phys_viol_v = torch.tensor(0.0) if P else base[IDX["phys_viol"]]
                        # build v functionally (no in-place index assignment on a tensor that
                        # mixes graph-tracked and constant entries -- avoids autograd version
                        # mismatch on repeated in-place mutation across iterations)
                        cells = []
                        for idx in range(len(FEAT)):
                            if idx == IDX["level"]:
                                cells.append(level_t)
                            elif idx == IDX["redundant"]:
                                cells.append(redundant_v)
                            elif idx == IDX["resid"]:
                                cells.append(resid_v)
                            elif idx == IDX["abs_resid"]:
                                cells.append(abs_resid_v)
                            elif idx == IDX["hb_inc"]:
                                cells.append(hb_t)
                            elif idx == IDX["hb_frozen"]:
                                cells.append(torch.tensor(0.0))
                            elif idx == IDX["dlevel"]:
                                cells.append(torch.tensor(0.0))
                            elif idx == IDX["pump"]:
                                cells.append(pump_v)
                            elif idx == IDX["phys_viol"]:
                                cells.append(phys_viol_v)
                            else:
                                cells.append(base[idx])
                        v = torch.stack(cells)
                        rows.append(v)
                    wt = torch.stack(rows).unsqueeze(0)
                    logit = det.model(wt)
                    prob = torch.sigmoid(logit)
                    loss = logit.squeeze()
                    if it == 0:
                        init_logits.append(float(logit.detach()))
                    loss.backward()
                    opt.step()
                    with torch.no_grad():
                        level_t.clamp_(lo_level, hi_level)
                        hb_t.clamp_(lo_hb, hi_hb)
                    p = float(prob.detach())
                    logit_val = float(logit.detach())
                    if p < best_prob:
                        best_prob = p
                    if p < thr:
                        evaded_this_restart = True
                final_logits.append(logit_val)
                if evaded_this_restart:
                    hit_budget_all = False
    margin = {
        "mean_initial_logit": float(np.mean(init_logits)),
        "mean_final_logit": float(np.mean(final_logits)),
        "mean_logit_delta": float(np.mean(final_logits) - np.mean(init_logits)),
    }
    return best_prob, hit_budget_all, margin


def main():
    det, thr5, Xho, yho, aho, match = reconstruct_gru()
    if not match:
        log("ABORTING stronger-attack comparison: reconstruction did not match the stored "
            "model's held-out AUC, so results would not be attributable to the ORIGINAL "
            "committed GRU. Reporting the mismatch as the result.")
        json.dump({"determinism_match": False}, open(os.path.join(OUT, "gru_pgd_check.json"), "w"), indent=2)
        with open(os.path.join(OUT, "gru_pgd_check.log"), "w") as f:
            f.write("\n".join(lines) + "\n")
        return

    p_ho = det.proba(Xho)
    pred5 = (p_ho >= thr5).astype(int)
    results = {"seed": SEED, "restarts": RESTARTS, "iters": ITERS, "thr5": float(thr5)}

    log("\nNOTE: the 64.6% baseline-detected evasion-survival figure reported earlier for GRU "
        "is UNVERIFIED pending this check and must not be cited as a robustness result until "
        "this stronger attack also fails to evade it.")
    for atype in ("low_slow", "noise_match"):
        mask_type = (aho == atype) & (yho == 1)
        baseline_detected = np.where(mask_type & (pred5 == 1))[0]
        n_base = len(baseline_detected)
        log(f"\n===== {atype}: {n_base} baseline-detected attack windows =====")
        still_after_pgd = 0
        n_hit_budget = 0
        delta_logits = []
        final_logits = []
        for i in baseline_detected:
            min_prob, hit_budget, margin = pgd_attack(det, Xho[i], thr5)
            evaded = min_prob < thr5
            if not evaded:
                still_after_pgd += 1
            if hit_budget:
                n_hit_budget += 1
            delta_logits.append(margin["mean_logit_delta"])
            final_logits.append(margin["mean_final_logit"])
        recall_after = still_after_pgd / n_base if n_base else None
        mean_delta = float(np.mean(delta_logits)) if delta_logits else None
        mean_final = float(np.mean(final_logits)) if final_logits else None
        log(f"  PGD evasion: {still_after_pgd}/{n_base} STILL detected after stronger attack "
            f"(recall_after_pgd={recall_after}) | {n_hit_budget}/{n_base} windows hit the "
            f"iteration budget on every restart without evading")
        log(f"  convergence diagnostic: mean logit moved by {mean_delta} (optimizer effect size) "
            f"to a mean final logit of {mean_final} -- a delta near 0 would indicate the "
            f"gradient carried no usable signal (gradient masking); a large negative delta that "
            f"still ends above the decision boundary indicates the optimizer DID converge but "
            f"the model's decision surface is genuinely far from the attacker-reachable region.")
        results[atype] = {"n_baseline_detected": n_base,
                          "still_detected_after_pgd": still_after_pgd,
                          "recall_after_pgd": recall_after,
                          "n_hit_budget": n_hit_budget,
                          "mean_logit_delta": mean_delta,
                          "mean_final_logit": mean_final}

    json.dump(results, open(os.path.join(OUT, "gru_pgd_check.json"), "w"), indent=2)
    with open(os.path.join(OUT, "gru_pgd_check.log"), "w") as f:
        f.write("\n".join(lines) + "\n")
    log(f"\nwritten to {OUT}/gru_pgd_check.{{log,json}}")


if __name__ == "__main__":
    main()
