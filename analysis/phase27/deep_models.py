#!/usr/bin/env python3
"""
Phase 2.7 step 7: deep-learning comparison (1D-CNN, then GRU/LSTM if RAM allows).

SAME leakage-free protocol as the light models (eval_light.py / eval_light2.py):
  * Windowed sequences: W=10 consecutive 1 Hz samples (~10 s, inside the ~8.5-32 s overflow
    margin window) per recording, FEAT_FULL (13 engineered features) per timestep, label =
    label of the LAST row in the window. Windows never cross a recording boundary (no leakage).
  * Model selection: GroupKFold(5) over TRAIN recordings, 2 candidate architectures sizes per
    model type, score = mean AUC. Train folds only.
  * LORO cross-val: best config, STRICT leave-one-recording-out over ALL TRAIN recordings
    (same 109-fold loop as the light models -- not a subsample; see figdata13/integrity/
    integrity_checks.py 1b for why that distinction matters).
  * Threshold: split TRAIN into core/val (stratified, same helper as eval_light.py), fit best
    config on core, no post-hoc calibration layer (raw sigmoid output used directly, unlike the
    isotonic/sigmoid calibration applied to the tree models -- documented simplification).
    Thresholds set on VAL benign windows at 1% and 5% FP (same recipe as eval_light2.py).
  * Held-out: evaluate ONCE, per-class P/R/F1, per-attack-type recall with Clopper-Pearson CIs,
    at both FP targets.
  * Adversarial evasion: the SAME Part-A method (adv_evasion.py) -- the 16 physically-bounded
    knob combinations (coherent redundant, forge heartbeat, report safe level, hide pump) --
    applied UNIFORMLY to every row inside a window (a sustained MITM forges the whole window,
    not one timestep), evaluated against the deployed (5% FP) model.
  * RAM monitored every epoch via psutil; if available RAM drops below a guard threshold or a
    model clearly overfits (train AUC near 1.0 with LORO AUC collapsing), that is recorded as
    the result, not hidden, and the run moves on.

Run with the xgboost venv python (torch CPU installed into it this round):
  python deep_models.py --arch cnn
  python deep_models.py --arch gru
  python deep_models.py --arch lstm
Outputs: figdata13/deep/{<arch>.log, <arch>_results.json}
"""
import os, sys, json, time, argparse, importlib.util
from collections import OrderedDict, defaultdict
import numpy as np
import psutil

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
W = 10                      # window length (samples, 1 Hz -> ~10 s)
OUTDIR = "figdata13/deep"
FP_TARGETS = [0.01, 0.05]
SAFE_TARGET = 72.0
RAM_GUARD_MB = 800          # abort a run if available RAM drops below this
LOG = None


def log(*a):
    s = " ".join(str(x) for x in a); print(s)
    if LOG: LOG.write(s + "\n"); LOG.flush()


def avail_mb():
    return psutil.virtual_memory().available / 1e6


# ---------------------------------------------------------------- windows ----
def make_windows(df, feats=FEAT, w=W, split_tag=None):
    """Per-recording consecutive windows, time-ordered, never crossing a recording boundary.
    split_tag (e.g. "train"/"heldout"), if given, is prefixed onto every group id. This closes
    a latent (never-triggered) risk flagged in the step-7 review: train and heldout recordings
    can share a literal filename/recording-ID string (different content, two independent
    collection runs each numbering their own reps from 1) -- harmless today because train and
    heldout are always windowed in SEPARATE calls, but a future script that merged the frames
    before a GroupKFold/LORO split would otherwise treat two DIFFERENT recordings as one group.
    Returns X (N,w,F) float32, y (N,), groups (N,) str, atypes (N,) str, n_recs_too_short."""
    Xs, ys, gs, ats = [], [], [], []
    too_short = 0
    for rec, sub in df.groupby("recording"):
        sub = sub.sort_values("t_rel")
        vals = sub[feats].values.astype(np.float32)
        labs = sub["label"].values.astype(int)
        at = sub["atype"].values[0] if len(sub) else ""
        n = len(sub)
        if n < w:
            too_short += 1
            continue
        gid = f"{split_tag}_{rec}" if split_tag else rec
        for i in range(w - 1, n):
            Xs.append(vals[i - w + 1:i + 1])
            ys.append(labs[i])
            gs.append(gid)
            ats.append(at)
    X = np.stack(Xs).astype(np.float32)
    y = np.array(ys, dtype=int)
    g = np.array(gs)
    a = np.array(ats)
    return X, y, g, a, too_short


# ---------------------------------------------------------------- models -----
def build_torch_model(arch, feat_dim, hidden):
    import torch, torch.nn as nn

    class CNN1D(nn.Module):
        def __init__(self, f, h):
            super().__init__()
            self.c1 = nn.Conv1d(f, h, kernel_size=3, padding=1)
            self.c2 = nn.Conv1d(h, h * 2, kernel_size=3, padding=1)
            self.pool = nn.AdaptiveAvgPool1d(1)
            self.fc = nn.Linear(h * 2, 1)
            self.act = nn.ReLU()

        def forward(self, x):          # x: (B, W, F) -> conv wants (B, F, W)
            x = x.transpose(1, 2)
            x = self.act(self.c1(x))
            x = self.act(self.c2(x))
            x = self.pool(x).squeeze(-1)
            return self.fc(x).squeeze(-1)

    class RNN(nn.Module):
        def __init__(self, f, h, cell):
            super().__init__()
            rnn_cls = nn.GRU if cell == "gru" else nn.LSTM
            self.rnn = rnn_cls(f, h, batch_first=True)
            self.fc = nn.Linear(h, 1)

        def forward(self, x):          # x: (B, W, F)
            out, _ = self.rnn(x)
            last = out[:, -1, :]
            return self.fc(last).squeeze(-1)

    if arch == "cnn":
        return CNN1D(feat_dim, hidden)
    if arch == "gru":
        return RNN(feat_dim, hidden, "gru")
    if arch == "lstm":
        return RNN(feat_dim, hidden, "lstm")
    raise ValueError(arch)


class TorchDetector:
    """model + .proba(X) where X is (n, W, F) -- matches the Calibrated interface used by
    adv_evasion.py / eval_light2.py closely enough to reuse the same reporting code."""
    def __init__(self, model):
        self.model = model

    def proba(self, X):
        import torch
        self.model.eval()
        with torch.no_grad():
            t = torch.as_tensor(np.asarray(X, dtype=np.float32))
            if t.ndim == 2:
                t = t.unsqueeze(0)
            logits = self.model(t)
            return torch.sigmoid(logits).numpy()


def fit_torch(arch, Xtr, ytr, hidden=16, epochs=8, lr=1e-3, batch_size=128, tag="fit",
              ram_guard=True):
    """Train with BCEWithLogitsLoss (pos_weight for class imbalance). Logs RAM each epoch.
    Returns (TorchDetector, aborted:bool, reason:str|None)."""
    import torch, torch.nn as nn
    torch.manual_seed(SEED)
    model = build_torch_model(arch, Xtr.shape[-1], hidden)
    n_pos = max(1, int(ytr.sum())); n_neg = max(1, len(ytr) - n_pos)
    pos_weight = torch.tensor([n_neg / n_pos], dtype=torch.float32)
    crit = nn.BCEWithLogitsLoss(pos_weight=pos_weight)
    opt = torch.optim.Adam(model.parameters(), lr=lr)
    Xt = torch.as_tensor(Xtr, dtype=torch.float32)
    yt = torch.as_tensor(ytr, dtype=torch.float32)
    n = len(Xt)
    rng = np.random.default_rng(SEED)
    aborted, reason = False, None
    for ep in range(epochs):
        perm = rng.permutation(n)
        model.train()
        tot_loss = 0.0
        for i in range(0, n, batch_size):
            idx = perm[i:i + batch_size]
            xb, yb = Xt[idx], yt[idx]
            opt.zero_grad()
            logits = model(xb)
            loss = crit(logits, yb)
            loss.backward()
            opt.step()
            tot_loss += float(loss) * len(idx)
        a_mb = avail_mb()
        log(f"    [{tag}] epoch {ep+1}/{epochs} loss={tot_loss/n:.4f} avail_ram_mb={a_mb:.0f}")
        if ram_guard and a_mb < RAM_GUARD_MB:
            aborted, reason = True, f"available RAM {a_mb:.0f}MB < guard {RAM_GUARD_MB}MB at epoch {ep+1}"
            log(f"    [{tag}] ABORTED: {reason}")
            break
    return TorchDetector(model), aborted, reason


# ---------------------------------------------------------------- CV / eval --
def auc_safe(y, p):
    from sklearn.metrics import roc_auc_score
    return float(roc_auc_score(y, p)) if len(set(y)) > 1 else None


def select_params(arch, Xtr, ytr, gtr, candidates, epochs):
    """GroupKFold(5) over TRAIN windows; score = mean AUC. Returns best hidden size + table."""
    from sklearn.model_selection import GroupKFold
    gkf = GroupKFold(n_splits=5)
    table = []
    best = None
    for hidden in candidates:
        aucs = []
        for tri, vai in gkf.split(Xtr, ytr, gtr):
            det, aborted, reason = fit_torch(arch, Xtr[tri], ytr[tri], hidden=hidden,
                                              epochs=epochs, tag=f"sel-h{hidden}")
            if aborted:
                aucs.append(float("nan")); continue
            p = det.proba(Xtr[vai])
            a = auc_safe(ytr[vai], p)
            aucs.append(a if a is not None else float("nan"))
        valid = [a for a in aucs if not np.isnan(a)]
        mean_auc = float(np.mean(valid)) if valid else None
        row = {"hidden": hidden, "cv_auc_mean": mean_auc,
               "cv_auc_sd": float(np.std(valid)) if valid else None, "n_valid_folds": len(valid)}
        table.append(row)
        if mean_auc is not None and (best is None or mean_auc > best["cv_auc_mean"]):
            best = row
    if best is None:
        best = table[0]
    return best, table


def loro_cv(arch, hidden, X, y, groups, epochs):
    """Strict leave-one-recording-out over ALL recordings (no subsampling).
    Also returns per_fold_auc: {recording_id: auc} for two-class folds, so a fair paired
    comparison against another model's LORO (matched by recording id) is possible later."""
    from sklearn.metrics import f1_score
    recs = sorted(set(groups))
    aucs, f1s = [], []
    per_fold_auc = {}
    n_aborted = 0
    for ri, r in enumerate(recs):
        te = groups == r; tr = ~te
        yte = y[te]
        det, aborted, reason = fit_torch(arch, X[tr], y[tr], hidden=hidden, epochs=epochs,
                                          tag=f"loro-{ri+1}/{len(recs)}")
        if aborted:
            n_aborted += 1
            continue
        p = det.proba(X[te])
        pred = (p >= 0.5).astype(int)
        f1s.append(f1_score(yte, pred, zero_division=0))
        if len(set(yte)) > 1:
            a = auc_safe(yte, p)
            aucs.append(a)
            per_fold_auc[str(r)] = a
    return {"n_recordings": len(recs), "auc_n": len(aucs),
            "auc_mean": float(np.mean(aucs)) if aucs else None,
            "auc_sd": float(np.std(aucs)) if aucs else None,
            "f1_mean": float(np.mean(f1s)) if f1s else None,
            "f1_sd": float(np.std(f1s)) if f1s else None,
            "n_aborted_folds": n_aborted,
            "per_fold_auc": per_fold_auc}


def per_type_recall(pred, yho, atypes):
    out = OrderedDict()
    atk = yho == 1
    for at in ATTACK_TYPES:
        sel = (atypes == at) & atk
        n = int(sel.sum()); k = int(pred[sel].sum())
        out[at] = {"k": k, "n": n, "recall": (k / n) if n else None, "ci95": clopper_pearson(k, n)}
    return out


# ---------------------------------------------------------------- evasion ---
def apply_knob(row, C, H, L, P):
    """Same 4-knob transform as adv_evasion.py's evade_candidates, for ONE row."""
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
    return v


def min_evasion_score_window(det, window):
    """window: (W,F). Apply EVERY one of the 16 knob combos to ALL rows uniformly (a sustained
    MITM forges the whole window), score with the model, return (min_prob, n_knobs_at_min)."""
    best_p, best_k = 1.0, 0
    cands = []
    for C in (0, 1):
        for H in (0, 1):
            for L in (0, 1):
                for Pk in (0, 1):
                    w2 = np.stack([apply_knob(window[t], C, H, L, Pk) for t in range(window.shape[0])])
                    cands.append((C + H + L + Pk, w2))
    V = np.stack([c[1] for c in cands])
    probs = det.proba(V)
    i = int(np.argmin(probs))
    return float(probs[i]), int(cands[i][0])


def evasion_eval(det, thr, Xho, yho, at_ho, baseline_pred, max_rows=None):
    """Evasion recall CONDITIONED ON BASELINE DETECTION (review item 5): you cannot "evade" a
    detection that never fired. Only attack windows with baseline_pred==1 (already caught
    before any attacker perturbation) are subjected to the knob search; the denominator is the
    number of baseline-detected attack windows, NOT all attack windows. Attack types with ZERO
    baseline detections are reported separately as "0/0" (undefined evasion rate), distinct
    from a type that was detected and then evaded to 0."""
    atk = np.where(yho == 1)[0]
    baseline_detected = atk[baseline_pred[atk] == 1]
    if max_rows is not None and len(baseline_detected) > max_rows:
        rng = np.random.default_rng(SEED)
        baseline_detected = rng.choice(baseline_detected, size=max_rows, replace=False)
        capped = True
    else:
        capped = False
    still = np.zeros(len(yho), dtype=int)
    knobs = []
    for i in baseline_detected:
        mp, nk = min_evasion_score_window(det, Xho[i])
        still[i] = 1 if mp >= thr else 0
        if still[i] == 0:
            knobs.append(nk)
    mask = np.zeros(len(yho), dtype=bool); mask[baseline_detected] = True
    k = int(still[mask].sum()); n = int(mask.sum())

    # per-type breakdown over baseline-detected windows only, + separately flag 0-baseline types
    per_type = OrderedDict()
    zero_baseline_types = []
    for at in ATTACK_TYPES:
        type_atk = (at_ho == at) & (yho == 1)
        n_base = int((baseline_pred[type_atk] == 1).sum())
        if n_base == 0:
            zero_baseline_types.append(at)
            per_type[at] = {"k": 0, "n": 0, "recall": None, "ci95": (float("nan"), float("nan")),
                            "note": "0 baseline detections -- evasion undefined, not 0.000"}
        else:
            type_mask = type_atk & mask
            k_t = int(still[type_mask].sum()); n_t = int(type_mask.sum())
            per_type[at] = {"k": k_t, "n": n_t, "recall": (k_t / n_t) if n_t else None,
                            "ci95": clopper_pearson(k_t, n_t)}

    return {"attack_recall_among_baseline_detected": {
                "k": k, "n": n, "rate": k / n if n else None, "ci95": clopper_pearson(k, n)},
            "per_type": per_type,
            "zero_baseline_detection_types": zero_baseline_types,
            "knobs_to_evade_median": float(np.median(knobs)) if knobs else None,
            "evaluated_rows": n, "capped": capped,
            "total_attack_windows": int(len(atk)),
            "total_baseline_detected": int(len(baseline_detected)) if not capped else None}


def _ci(t): return f"[{t[0]:.3f},{t[1]:.3f}]" if t[0] == t[0] else "[nan,nan]"


# ---------------------------------------------------------------- main ------
def main():
    global LOG
    ap = argparse.ArgumentParser()
    ap.add_argument("--arch", required=True, choices=["cnn", "gru", "lstm"])
    ap.add_argument("--sel-epochs", type=int, default=5)
    ap.add_argument("--loro-epochs", type=int, default=6)
    ap.add_argument("--final-epochs", type=int, default=10)
    ap.add_argument("--hiddens", default="8,16")
    ap.add_argument("--evasion-cap", type=int, default=400,
                    help="max attack windows scored for evasion (16x forward passes each; "
                         "caps wall-clock, documented in output if triggered)")
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--tag", default=None, help="output filename tag, default = --arch")
    args = ap.parse_args()
    global SEED
    SEED = args.seed
    el.SEED = args.seed   # also vary the core/val split (el.stratified_core_val uses el.SEED)
    tag = args.tag or args.arch
    os.makedirs(OUTDIR, exist_ok=True)
    LOG = open(os.path.join(OUTDIR, f"{tag}.log"), "w")
    np.random.seed(SEED)
    log(f"Phase 2.7 step 7: deep model {args.arch} | seed {SEED} | W={W} | "
        f"{time.strftime('%Y-%m-%d %H:%M:%S')}")
    log(f"avail RAM at start: {avail_mb():.0f} MB")

    train = el.load_split("figdata12/train"); ho = el.load_split("figdata12/heldout")
    log(f"TRAIN {len(train)} rows/{train['recording'].nunique()} recs | "
        f"HELD-OUT {len(ho)} rows/{ho['recording'].nunique()} recs")

    Xtr_w, ytr_w, gtr_w, atr_w, too_short_tr = make_windows(train, split_tag="train")
    Xho_w, yho_w, gho_w, aho_w, too_short_ho = make_windows(ho, split_tag="heldout")
    assert not (set(gtr_w) & set(gho_w)), \
        "train/heldout window group IDs intersect -- this must never happen"
    log(f"windows (W={W}): TRAIN {len(Xtr_w)} (from {train['recording'].nunique()-too_short_tr} "
        f"usable recs, {too_short_tr} too-short SKIPPED) | HELD-OUT {len(Xho_w)} "
        f"({ho['recording'].nunique()-too_short_ho} usable, {too_short_ho} skipped)")
    if too_short_tr or too_short_ho:
        log(f"NEGATIVE RESULT: {too_short_tr} train / {too_short_ho} held-out recordings had "
            f"fewer than W={W} rows and were excluded from the windowed protocol entirely "
            f"(not interpolated, not padded).")

    results = {"arch": args.arch, "seed": SEED, "window": W, "fp_targets": FP_TARGETS,
               "too_short_train_recs": too_short_tr, "too_short_heldout_recs": too_short_ho,
               "train_windows": int(len(Xtr_w)), "heldout_windows": int(len(Xho_w))}

    # ---- model selection: GroupKFold(5), small candidate set ----
    hiddens = [int(h) for h in args.hiddens.split(",")]
    log(f"\n===== MODEL SELECTION (GroupKFold5, candidates hidden={hiddens}, "
        f"{args.sel_epochs} epochs/fold) =====")
    best, table = select_params(args.arch, Xtr_w, ytr_w, gtr_w, hiddens, args.sel_epochs)
    log(f"selection table: {table}")
    log(f"BEST hidden={best['hidden']} cv_auc={best['cv_auc_mean']} (n_valid_folds={best['n_valid_folds']}/5)")
    results["selection"] = {"best": best, "table": table}

    # ---- LORO: full leave-one-recording-out over ALL train recordings ----
    log(f"\n===== LORO (STRICT, {train['recording'].nunique()-too_short_tr} recordings, "
        f"{args.loro_epochs} epochs/fold) =====")
    loro = loro_cv(args.arch, best["hidden"], Xtr_w, ytr_w, gtr_w, args.loro_epochs)
    log(f"LORO AUC {loro['auc_mean']}+/-{loro['auc_sd']} (auc_n={loro['auc_n']}, "
        f"aborted_folds={loro['n_aborted_folds']})")
    results["loro_cv"] = loro

    # ---- final fit on core, threshold on val, evaluate ONCE on held-out ----
    log(f"\n===== FINAL FIT (core/val split, {args.final_epochs} epochs) =====")
    core_m, val_m, _ = el.stratified_core_val(train, FEAT)
    # map row-level core/val masks to window-level: a window's group (recording) determines it
    val_recs = set(train.loc[val_m, "recording"])
    # gtr_w group ids are prefixed "train_<rec>" (group-ID fix); val_recs are bare -- must
    # prefix the same way before comparing, or is_val_w is silently all-False (0 val windows,
    # which breaks threshold_at_fp's fallback-to-0.5 path for every fp target).
    val_recs_prefixed = {f"train_{r}" for r in val_recs}
    is_val_w = np.isin(gtr_w, list(val_recs_prefixed))
    Xc, yc = Xtr_w[~is_val_w], ytr_w[~is_val_w]
    Xv, yv = Xtr_w[is_val_w], ytr_w[is_val_w]
    log(f"core windows {len(Xc)} / val windows {len(Xv)} (val recs n={len(val_recs)})")
    # review follow-up: no silent threshold fallback -- an empty/degenerate val split means
    # the final fit trained on MORE windows than the protocol intends (core should be ~70% of
    # train, not ~100%) AND there is no real benign distribution to calibrate a threshold from.
    # Both held-out AUC (different training set) and the threshold (no fallback-to-0.5) must be
    # refused in that case rather than silently producing numbers that look normal.
    if len(Xv) == 0 or int((yv == 0).sum()) == 0:
        raise RuntimeError(f"val split produced {len(Xv)} windows ({int((yv==0).sum())} benign) "
                            f"out of {len(val_recs)} val recordings -- refusing to fit/calibrate "
                            f"on a broken core/val split instead of silently falling back")
    det, aborted, reason = fit_torch(args.arch, Xc, yc, hidden=best["hidden"],
                                      epochs=args.final_epochs, tag="final")
    if aborted:
        log(f"FINAL FIT ABORTED: {reason} -- reporting OOM-risk as the result, no held-out numbers.")
        results["final_fit_aborted"] = reason
        json.dump(results, open(os.path.join(OUTDIR, f"{tag}_results.json"), "w"), indent=2)
        log(f"\nwritten to {OUTDIR}/{tag}_results.json (partial -- aborted)")
        LOG.close(); return

    pv_benign = det.proba(Xv)[yv == 0]
    p_ho = det.proba(Xho_w)
    auc_ho = auc_safe(yho_w, p_ho)
    log(f"held-out AUC: {auc_ho}")
    results["heldout_auc"] = auc_ho
    results["val_split_audit"] = {"core_windows": int(len(Xc)), "val_windows": int(len(Xv)),
                                   "val_recordings": int(len(val_recs)),
                                   "val_benign_windows": int((yv == 0).sum())}

    ops = {}
    pred5 = None
    for fp in FP_TARGETS:
        thr = e2.threshold_at_fp(pv_benign, fp)
        pred = (p_ho >= thr).astype(int)
        if fp == 0.05:
            pred5 = pred
        from sklearn.metrics import precision_recall_fscore_support
        P, R, F, S = precision_recall_fscore_support(yho_w, pred, labels=[0, 1], zero_division=0)
        atk = yho_w == 1; ben = yho_w == 0
        k_atk = int(pred[atk].sum()); n_atk = int(atk.sum())
        realised_val_fp = float((pv_benign >= thr).mean())
        rec = {"threshold": thr,
               "val_benign_n": int(len(pv_benign)),
               "realised_val_fp": realised_val_fp,
               "per_class": {"benign": {"precision": float(P[0]), "recall": float(R[0]),
                                        "f1": float(F[0]), "support": int(S[0])},
                            "attack": {"precision": float(P[1]), "recall": float(R[1]),
                                       "f1": float(F[1]), "support": int(S[1])}},
               "attack_recall": {"k": k_atk, "n": n_atk, "rate": k_atk / n_atk if n_atk else None,
                                 "ci95": clopper_pearson(k_atk, n_atk)},
               "heldout_fp_rate": float(pred[ben].mean()),
               "per_attack_type_recall": per_type_recall(pred, yho_w, aho_w)}
        ops[f"fp{int(fp*100)}"] = rec
        log(f"[FP target {int(fp*100)}%] thr={thr:.4f} val_benign_n={len(pv_benign)} "
            f"realised_val_fp={realised_val_fp:.4f} attack_recall={rec['attack_recall']['rate']:.3f} "
            f"CI{_ci(rec['attack_recall']['ci95'])} heldout_fp={rec['heldout_fp_rate']:.3f}")
        for at, d in rec["per_attack_type_recall"].items():
            r = f"{d['recall']:.3f}" if d["recall"] is not None else "NA"
            log(f"    {at:12} {d['k']:>3}/{d['n']:<3}={r} CI{_ci(d['ci95'])}")
    results["operating_points"] = ops

    # ---- Part-A-style white-box evasion at the 5% FP operating point ----
    log(f"\n===== EVASION (5% FP operating point, windowed, cap={args.evasion_cap}) =====")
    thr5 = ops["fp5"]["threshold"]
    ev = evasion_eval(det, thr5, Xho_w, yho_w, aho_w, pred5, max_rows=args.evasion_cap)
    r = ev["attack_recall_among_baseline_detected"]
    log(f"evasion recall AMONG BASELINE-DETECTED: {r['rate']} CI{_ci(r['ci95'])} "
        f"(n={ev['evaluated_rows']} baseline-detected attack windows out of "
        f"{ev['total_attack_windows']} total attack windows, capped={ev['capped']})")
    if ev["zero_baseline_detection_types"]:
        log(f"  zero-baseline-detection types (evasion UNDEFINED, not 0.000): "
            f"{ev['zero_baseline_detection_types']}")
    results["evasion"] = ev

    results["avail_ram_mb_end"] = avail_mb()
    json.dump(results, open(os.path.join(OUTDIR, f"{tag}_results.json"), "w"), indent=2)
    log(f"\nwritten to {OUTDIR}/{tag}_results.json")
    LOG.close()


if __name__ == "__main__":
    main()
