# CHECK-IN step 7 — Deep-learning comparison (1D-CNN, GRU, LSTM) vs XGBoost

Same leakage-free protocol as the light models: windowed (W=10 samples, ~10s) over
FEAT_FULL, GroupKFold(5) selection, STRICT 109-fold LORO over ALL train recordings,
threshold at 1%/5% FP on a held-out core/val split, evaluated ONCE on held-out, then the
SAME Part-A white-box constrained evasion (16 physically-bounded knob combos) at the 5% FP
point. Keep ALL negatives.

**This file supersedes the original check-in (c2a7109) after a full review round (9
follow-up commits, listed at the bottom). Numbers that changed during review are marked.**

## Headline table (corrected)

| | XGBoost (reference) | 1D-CNN | GRU | LSTM |
|---|---|---|---|---|
| LORO AUC, mean-per-fold (n=50/109 two-class folds) | 0.852 ± 0.183 (matched, item 2) | 0.713 ± 0.375 | 0.416 ± 0.453 | 0.639 ± 0.405 |
| **LORO AUC, pooled** (all 109 folds' out-of-fold scores concatenated) | 0.936 | **0.925** | **0.890** | **0.896** |
| Held-out AUC | ~0.94 | **0.949** | 0.909 | 0.931 |
| Recall @ 5% FP (held-out) | ~0.55-0.65 (RF 0.647 best) | 0.319 | 0.387 | **0.393** |
| Held-out FP @ "1%" target (k/n, CP95%) | 22/3438=0.0064 [0.0040,0.0097] | 0/3042=0.0000 [0.0000,0.0012] | 74/3042=0.0243 [0.0191,0.0304] | 73/3042=0.0240 [0.0189,0.0301] |
| Held-out FP @ "5%" target (k/n, CP95%) | 152/3438=0.0442 [0.0376,0.0516] | 1/3042=0.0003 [0.0000,0.0018] | 199/3042=0.0654 [0.0569,0.0748] | 133/3042=0.0437 [0.0367,0.0516] |
| hb_perfect recall @5%FP | 0.36 (XGB, cf. earlier round) | 0/392=0.000 | 0/392=0.000 | 0/392=0.000 |
| multi_reg recall @5%FP | n/a (not separately reported before) | 0/373=0.000 | 0/373=0.000 | **139/373=0.373** |
| **Evasion recall, among baseline-detected windows only** (CORRECTED, item 5) | 0.000 (fully evaded) | **0/599=0.000** | **469/726=0.646** | **0/736=0.000** |

The evasion row is now conditioned on windows the model actually caught before the attack
(see item 5 below) -- the old row mixed "never detected to begin with" into the denominator
and is no longer used.

## Paired comparison (item 2): is XGBoost actually better per fold?

Wilcoxon signed-rank test, XGBoost vs each DL model, matched on the SAME 50 two-class LORO
folds (n=50 paired recordings):

| vs | XGBoost median | DL median | XGBoost mean±sd | DL mean±sd | W | p |
|---|---|---|---|---|---|---|
| CNN | 0.950 | **0.980** | 0.852±0.183 | 0.714±0.375 | 435.0 | **0.117 (NOT significant)** |
| GRU | 0.950 | 0.071 | 0.852±0.183 | 0.416±0.453 | 61.0 | 6.47e-08 |
| LSTM | 0.950 | 0.837 | 0.852±0.183 | 0.639±0.405 | 295.0 | 2.65e-03 |

CNN's lower MEAN per-fold AUC is driven by a skewed tail of a few very bad folds, not by
consistently worse typical performance -- its MEDIAN per-fold AUC (0.980) is actually
higher than XGBoost's, and the paired test cannot reject "no difference" for CNN. XGBoost
is reliably better than GRU and LSTM fold-by-fold (both p<0.01).
Source: `figdata13/deep/review/fair_loro_compare.{log,json}` (commit f0843fe).

## Why does mean-per-fold LORO AUC look so much worse than held-out AUC?

Follow-up check (not leakage -- leakage was already ruled out in item 1): mean-per-fold LORO
AUC averages 109 small, independently-noisy fold AUCs, some from folds with very few
positive/negative windows (a single short recording). **Pooled LORO AUC** -- concatenating
every fold's out-of-fold (y_true, score) into ONE test set before computing AUC -- is close
to held-out AUC for every model:

| | mean-per-fold LORO | pooled LORO | held-out | gap (held-out − pooled) |
|---|---|---|---|---|
| CNN | 0.713±0.375 | 0.9245 | 0.9485 | 0.0240 |
| GRU | 0.416±0.453 | 0.8896 | 0.9090 | 0.0195 |
| LSTM | 0.639±0.405 | 0.8957 | 0.9306 | 0.0348 |

The gap shrinks from 0.235-0.493 (mean-per-fold) to 0.020-0.035 (pooled). Conclusion: the
large "LORO much worse than held-out" framing used in the original check-in was mostly a
mean-of-noisy-small-folds artifact, not a real generalization problem.
Source: `figdata13/deep/review/pooled_loro.{log,json}` (commit 875c20c).

## GRU evasion stronger-attack sanity check (item 4)

The 64.6% combined baseline-detected evasion-survival figure was flagged as unverified
until tested against a stronger attack. White-box confirmed (`pgd_attack` calls
`det.model()` directly). Continuous PGD (Adam, lr=0.5, 50 iters x 5 restarts x 4 binary
C/P combos, relaxing level/hb_inc continuously within their physical bounds) vs the
original discrete 16-combo enumeration:

| type | discrete-attack recall | PGD recall | n_hit_budget | mean_logit_delta | mean_final_logit |
|---|---|---|---|---|---|
| low_slow | 341/346=0.986 | 341/346=**0.986** (unchanged) | 341/346 | -0.119 | +2.03 |
| noise_match | 128/364=0.352 | 106/364=**0.291** (weaker under PGD) | 106/364 | -0.097 | +1.80 |
| combined | 469/710=0.661* | 447/710=**0.630** | -- | -- | -- |

(*the original combined figure, 469/726=0.646, included 16 poll_sync baseline-detections
with 0 recall that are not part of this PGD re-check; 469/710 is the low_slow+noise_match-only
subtotal for a fair comparison.)

Diagnosis: mean_logit_delta is negative (not ~0) in both types, i.e. the optimizer
consistently moves the decision logit in the evading direction -- **no gradient masking**.
low_slow stays essentially untouched (mean final logit +2.03, far above the decision
boundary) because the model's decision surface for that attack type is genuinely far from
what the 2 continuous + 2 binary knobs can reach, not because the attack failed to run.
noise_match is LESS robust under the stronger attack (recall dropped further, 0.352->0.291).

**Conclusion: the ~65% combined evasion-survival figure for GRU is corroborated in
aggregate by this independent, stronger attack and can now be reported as a result (not
merely "unverified") -- but it should be reported PER TYPE going forward**: low_slow is
robust under both attacks; noise_match is only partially robust and gets weaker under a
stronger attacker.
Source: `figdata13/deep/review/gru_pgd_check.{log,json}` (commit dfe2c45).

## Leakage and group-ID hygiene (item 1 + follow-up)

- Train/held-out are content-disjoint (md5, 0 overlap) -- PASS, confirmed again after the fix.
- Windows never cross a recording or split boundary (window construction is per-recording,
  per-split; structurally impossible to merge) -- PASS.
- 43/109 train recordings originally shared a literal filename string with a different
  (content-disjoint) held-out recording -- a latent hygiene risk, not leakage, since
  `make_windows()` was always called separately per split. **Fixed**: `make_windows()` now
  takes a `split_tag` and prefixes every group id (`train_<rec>` / `heldout_<rec>`), and
  `main()` asserts the two group-id sets never intersect. Re-verified: 0 shared strings.
  Source: `figdata13/deep/review/leakage_check.log` (commits cf85f41, e278d8d).

## FP-rate wording (item 3, corrected)

Earlier wording wrongly attributed the FP overshoot at nominal "1%"/"5%" targets to "no
post-hoc calibration layer applied to the deep models." This was wrong: calibration
(isotonic or sigmoid) is a MONOTONIC transform, so a quantile-based threshold selects the
identical set of held-out rows whether set on raw or calibrated scores -- calibration
cannot change where a quantile falls. Corrected explanation: **threshold drift** between
the val split (used to pick the threshold) and the held-out split (different recordings
entirely) -- a genuine generalization-gap effect, not a calibration defect.

- XGBoost @5%: 4.42% [3.76,5.16] -- CI contains target, small drift.
- LSTM @5%: 4.37% [3.67,5.16] -- CI contains target, small drift.
- GRU @5%: **6.54% [5.69,7.48]** -- CI excludes target, real liberal drift.
- CNN @5%: **0.03% [0.00,0.18]** -- CI excludes target on the conservative side (also helps
  explain CNN's low attack recall at this nominal point).

Full 1%/5% CP-CI table for all four models is in the headline table above.
Source: commit 785d68e.

## Evasion reporting methodology (item 5, corrected)

Original evasion "recall" divided (still-detected-after-attack) by (ALL attack windows of
that type), conflating "never detected to begin with" with "detected, then evaded."
Corrected: both numerator and denominator now restricted to windows the model actually
flagged BEFORE the attack (baseline-detected). Attack types with 0 baseline detections are
listed separately as undefined (not folded in as a misleading 0/0=0.000):

- CNN: 0/599 baseline-detected windows remained undetected... i.e. 0/599 survived (unchanged
  conclusion: still fully evaded, but now on the correct, smaller, honest denominator).
  `multi_reg` and `hb_perfect` had 0 baseline detections for CNN (undefined, not 0.000).
- GRU: 469/726 baseline-detected windows SURVIVED (0.646) -- this is the figure flagged in
  item 4 above as now corroborated, to be reported per-type.
- LSTM: 0/736 baseline-detected windows survived (0.000). Only `hb_perfect` had 0 baseline
  detections for LSTM (unlike CNN/GRU, LSTM did catch `multi_reg` at baseline: 139/373).

Source: commits 87eee6e (CNN), 13cc6c1 (GRU), eec3f50 (LSTM).

## Honest conclusions (updated)

1. **None of the three deep models clearly outperforms XGBoost** on this dataset (12,617
   train rows, 44 held-out recordings), but the picture is more nuanced after the paired
   test: CNN is NOT significantly worse than XGBoost per-fold (p=0.117); GRU and LSTM are
   (p<0.01). Recall@5%FP tops out at 0.393 (LSTM) vs XGBoost/RF's 0.55-0.65.
2. **Mean-per-fold LORO variance looks huge for the deep models, but pooled LORO AUC is
   close to held-out AUC for all three** -- the mean-per-fold number is a noisy summary
   statistic (many small/degenerate folds), not evidence of a real generalization problem.
3. **FP-rate threshold drift, not a calibration defect** -- see corrected wording above.
   Small for XGBoost/LSTM, liberal for GRU, conservative for CNN.
4. **Evasion**: CNN and LSTM are fully evaded among baseline-detected windows (0/599, 0/736).
   GRU is the exception (469/726=64.6% survive), now corroborated per-type by an independent
   stronger PGD attack: low_slow is robustly undetectable-by-attack (98.6% survive under
   both attacks), noise_match is less robust and gets WORSE under the stronger attack
   (35.2% -> 29.1% survive). This is reported as a real, attack-independent property of the
   GRU on low_slow, not an artifact of one weak attack or one training run on its own --
   though it is still only ONE seed (see "what was not done").
5. **hb_perfect (the stealthiest attack type) is missed by ALL THREE deep models at 0/392
   baseline detections** -- same story as XGBoost (recall 0.36 in the earlier round):
   heartbeat-matching is the hardest case for every detector tried so far.
6. **No RAM/OOM issues** across any run this round (selection, LORO, final fit, evasion,
   pooled LORO re-runs, PGD check): available RAM stayed >=11 GB throughout (15Gi total +
   8Gi swap never touched).

## What was NOT done (documented, not hidden)

- **3-seed robustness runs (item 6) are IN PROGRESS, not yet complete** as of this version
  of the file -- GRU, LSTM and CNN are each being re-run at 2 additional seeds (1, 7) beyond
  the existing seed=42, sequentially in the background
  (`analysis/phase27/run_seeds.sh` -> `figdata13/deep/{cnn,gru,lstm}_seed{1,7}_results.json`).
  This file will be updated with mean±sd across all 3 seeds once that finishes.
- The GRU evasion finding (item 4) is corroborated by a stronger attack but still comes
  from a SINGLE seed (42) until the item-6 runs land.
- No post-hoc probability calibration (isotonic/sigmoid) was added to the deep models --
  unrelated to the FP-rate drift (see item 3), this is a genuine remaining difference from
  XGBoost's pipeline.
- Architecture/hyperparameter search was a small 3-candidate hidden-size sweep per model
  (8/16/32), not an extensive search.

## Commit log for this round (supersedes the earlier, inaccurate "3 commits" count)

Original 4 commits (1 Dec 21, before this review):
`1717c9d` (CNN), `0a26912` (GRU), `4405c81` (LSTM), `c2a7109` (original check-in).

Review-round commits (this file's basis), in order:
`cf85f41` leakage check (item 1) | `e9e6341` force-add leakage log |
`785d68e` FP wording + CP CIs (item 3) |
`87eee6e` CNN corrected evasion methodology (items 2+5) |
`13cc6c1` GRU corrected evasion methodology (items 2+5) |
`e278d8d` group-ID collision fix (follow-up) |
`eec3f50` LSTM corrected evasion methodology (items 2+5) |
`f0843fe` fair LORO comparison + Wilcoxon (item 2) |
`875c20c` pooled LORO AUC (follow-up) |
`dfe2c45` GRU PGD stronger-attack check (item 4).

Item 6 (3-seed runs) and this consolidation commit remain to land.

source: figdata13/deep/{cnn,gru,lstm}_results.json, figdata13/deep/{cnn,gru,lstm}.log,
figdata13/deep/review/{leakage_check,fair_loro_compare,pooled_loro,gru_pgd_check}.{log,json}
