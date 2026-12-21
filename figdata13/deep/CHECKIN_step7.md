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

| vs | XGBoost median | DL median | XGBoost mean±sd | DL mean±sd | W | raw p | Holm-adj p | median(XGB−DL) 95% boot CI |
|---|---|---|---|---|---|---|---|---|
| CNN | 0.950 | **0.980** | 0.852±0.183 | 0.714±0.375 | 435.0 | 1.17e-01 | 1.17e-01 (not sig.) | 0.0000 [-0.0104, 0.1091] |
| GRU | 0.950 | 0.071 | 0.852±0.183 | 0.416±0.453 | 61.0 | 6.47e-08 | 1.94e-07 (SIGNIFICANT) | 0.4715 [0.0598, 0.6901] |
| LSTM | 0.950 | 0.837 | 0.852±0.183 | 0.639±0.405 | 295.0 | 2.65e-03 | 5.31e-03 (SIGNIFICANT) | 0.0254 [-0.0002, 0.1940] |

**CORRECTED WORDING**: for CNN the Wilcoxon test (after Holm correction across all 3 tests)
cannot reject "no median difference," and the bootstrap 95% CI on the median paired
difference (XGBoost − CNN) includes 0 ([-0.010, 0.109], width ~0.12). This is an **absence
of evidence of a difference, not evidence of equivalence** -- no TOST-style equivalence
test was run, and the CI is wide enough that a real difference up to ~0.11 AUC in either
direction is still statistically compatible with the data. CNN's lower MEAN per-fold AUC
is driven by a skewed tail of a few very bad folds (its MEDIAN, 0.980, is actually higher
than XGBoost's 0.950). GRU and LSTM remain significantly worse than XGBoost fold-by-fold
after Holm correction (both adjusted p<0.01); LSTM's bootstrap CI for the median difference
is borderline (lower bound -0.0002, essentially touching 0) despite the significant
Wilcoxon result -- the two tests ask slightly different questions (paired-sign test vs.
CI on the median of differences) and are reported together rather than reconciled into one
number.
Source: `figdata13/deep/review/fair_loro_compare.{log,json}` (commits f0843fe, 1d242c2).

## Why does mean-per-fold LORO AUC look so much worse than held-out AUC?

Follow-up check (not leakage -- leakage was already ruled out in item 1): mean-per-fold LORO
AUC averages 109 small, independently-noisy fold AUCs, some from folds with very few
positive/negative windows (a single short recording). **Pooled LORO AUC** -- concatenating
every fold's out-of-fold (y_true, score) into ONE test set before computing AUC -- is close
to held-out AUC for every model:

| | mean-per-fold LORO | pooled LORO | held-out AUC | gap (held-out − pooled) |
|---|---|---|---|---|
| XGBoost | 0.852±0.183 (matched 50-fold) | **0.9364** | ~0.94 (reference, non-windowed eval) | ~0.004 |
| CNN | 0.713±0.375 | **0.9245** | 0.9485 | 0.0240 |
| GRU | 0.416±0.453 | **0.8896** | 0.9090 | 0.0195 |
| LSTM | 0.639±0.405 | **0.8957** | 0.9306 | 0.0348 |

The gap shrinks from 0.235-0.493 (mean-per-fold) to 0.004-0.035 (pooled), for ALL FOUR
models including XGBoost. Conclusion: the large "LORO much worse than held-out" framing
used in the original check-in was mostly a mean-of-noisy-small-folds artifact, not a real
generalization problem -- and this is not unique to the deep models; XGBoost's own
mean-per-fold LORO (0.852) similarly understates its pooled/held-out performance (~0.94).
Source: `figdata13/deep/review/pooled_loro.{log,json}` (commit 875c20c).

## GRU evasion stronger-attack sanity check (item 4, CORRECTED for monotonicity + masking)

The 64.6% combined baseline-detected evasion-survival figure was flagged as unverified
until tested against a stronger attack. White-box confirmed (`pgd_attack` calls
`det.model()` directly).

**Monotonicity fix**: the first PGD-only pass reported a WORSE (higher-survival) number
for low_slow than the discrete attack's previously-cited figure -- impossible for a
genuinely stronger attack, and a sign the two numbers had been computed under inconsistent
conditions, not that PGD regressed. Recomputing BOTH attacks together, on the identical
baseline-detected windows, and reporting **worst-case survival (evaded by EITHER attack)**:

| type | n_baseline_detected | still(original) | still(PGD) | still(worst-case) |
|---|---|---|---|---|
| low_slow | 346 | 341 (0.9855) | 341 (0.9855) | **341 (0.9855)** -- identical, no discrepancy once computed consistently |
| noise_match | 364 | 128 (0.3516) | 106 (0.2912) | **106 (0.2912)** -- PGD is a genuine, monotone improvement here |

Source: `figdata13/deep/review/gradient_masking_check.{log,json}` (commit b0e9fe6).

**Gradient-masking checks** (low_slow only, fixed-seed subsample n=60/346, since this is
where PGD and the discrete attack agree and robustness is highest):
- *Budget sweep* (widen level/heartbeat bounds from physical out to an unphysical ±500
  range): physical 59/60 survive, 2x 59/60, 5x **0/60**, unbounded **0/60**. Survival
  collapses to 0% once bounds are unconstrained -- the model IS attackable in principle,
  just not within physically-plausible knob ranges. This rules out total masking: an
  unbounded attack DOES reach ~100% evasion as expected of a non-masked gradient.
  **Finer sweep** (13 intermediate budget levels, same subsample): survival stays >=70%
  out to "extra"=60 (extra = units of level/hb range added symmetrically beyond the
  physical bounds) and only collapses sharply between extra=60 and extra=80 (0.70 ->
  0.117); the 50%-survival crossover is at **extra=80**. The physical (feasible) attacker
  budget is extra=0 by definition, and the mean physical level range width itself is only
  ~8.3 units, so the crossover is roughly **10x the physical range's own width** --
  robustness is not a thin margin right at the boundary, it holds comfortably beyond the
  realistic attacker's reach (up to ~7x) before collapsing.
  Source: `figdata13/deep/review/budget_sweep_fine.{log,json}` (commit 36ca6fa).
- *Gradient-free cross-checks* at the physical budget: random search (500 samples/combo)
  59/60 survive, SPSA (zeroth-order gradient estimate) 60/60 survive, PGD (true gradient)
  59/60 survive. No gradient-free method outperforms PGD -> **no evidence of masking**.
- *Transfer attack*: CNN's own discrete-attack adversarial windows (which evade CNN 100%
  of the time on low_slow) replayed against GRU: only **1/60 (1.7%)** also evaded GRU --
  a small, likely noise-level rate, not the broad "transfer succeeds where PGD fails"
  pattern that would indicate masking.

**Conclusion (SEED=42 ONLY -- see the 3-seed section below for why this does not
generalize)**: for this one training run, low_slow robustness under physically-bounded
attacks is genuine (not masked) -- corroborated by three independent methods (unbounded-budget
sweep, gradient-free search, cross-model transfer). The ~65% combined evasion-survival figure
for GRU at seed=42 can be reported with the masking caveat removed, but must be presented
**per type**: low_slow is robustly undetectable by evasion within physical bounds at this seed
(0.986 survival, three ways verified); noise_match is only partially robust and gets WEAKER
under a stronger attacker (0.352 -> 0.291 survival) at this seed.
**However, the 3-seed run (item 6, below) shows low_slow survival collapses to 0.380 at
seed=7** -- so despite the masking checks ruling out a PGD-specific artifact, the underlying
robustness itself is NOT stable across different training runs, and the "low_slow is robustly
undetectable" framing must not be generalized beyond seed=42.
Source: `figdata13/deep/review/gru_pgd_check.{log,json}` (commit dfe2c45),
`figdata13/deep/review/gradient_masking_check.{log,json}` (commit b0e9fe6),
`figdata13/deep/review/budget_sweep_fine.{log,json}` (commit 36ca6fa).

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

## 3-seed robustness (item 6, COMPLETE)

GRU/LSTM/CNN each re-run at 2 additional seeds (1, 7) beyond the original seed=42, with the
SAME hyperparameters. **A bug was found and fixed mid-way**: the group-ID `split_tag` fix
(item 1 follow-up) broke the val-split mapping in `deep_models.py main()` for any run made
with it (prefixed group ids compared against bare `val_recs`), which silently fell back to
an uncalibrated threshold=0.5 for the first seed=1/7 attempt. Fixed in commit `cd86193`
(root cause, audit, and confirmation that seed=42 and all non-deep_models.py scripts were
never affected: `figdata13/deep/review/paper_numbers_audit.md`,
`figdata13/deep/review/seed42_val_split_check.md`). The broken first attempt is archived at
`figdata13/deep/review/broken_val_split_bug/` and excluded from every table below.

3-seed (42, 1, 7) mean±sd (population sd, `numpy.std` default `ddof=0`, n=3 -- noted per
advisor review; with sample sd `ddof=1` the same GRU last-column value would read 0.377 ±
0.243, not 0.377 ± 0.198), FIXED code only. **Column definition, made explicit (review
follow-up -- the earlier "evasion rate" label was ambiguous), cited from code**: the last
column is `evasion.attack_recall_among_baseline_detected.rate` from each results.json,
computed in `deep_models.py`'s `evasion_eval()` as `still[i] = 1 if mp >= thr else 0`
(line 336) then `k = still[mask].sum(); n = mask.sum()` (line 340) where `mp` is the
attacker's best (minimum-score) evasion attempt on a baseline-detected window -- i.e. **the
fraction of baseline-detected attack windows that are STILL DETECTED after the knob
attack** -- a DETECTION RECALL under attack, NOT an attacker success rate. **Higher = MORE
robust** (fewer windows evaded by the attacker); **lower = LESS robust** (more windows
evaded). Renamed below to avoid re-introducing the ambiguity:

| | LORO AUC (mean-per-fold) | held-out AUC | recall@5%FP | post-attack detection recall, baseline-cond. (higher = more robust) |
|---|---|---|---|---|
| CNN  | 0.684 ± 0.108 | 0.943 ± 0.010 | 0.401 ± 0.103 | 0.035 ± 0.050 |
| GRU  | 0.529 ± 0.119 | 0.915 ± 0.007 | 0.459 ± 0.168 | 0.377 ± 0.198 |
| LSTM | 0.570 ± 0.141 | 0.926 ± 0.017 | 0.392 ± 0.006 | 0.153 ± 0.216 |

**GRU per-type evasion survival, all 3 seeds (the result only counts if it holds on all
3, per explicit instruction)**:

| seed | low_slow recall | noise_match recall |
|---|---|---|
| 42 | 341/346 = 0.986 | 128/364 = 0.352 |
| 1  | 104/104 = 1.000 |  20/94  = 0.213 |
| 7  |  70/184 = 0.380 |   0/143 = 0.000 |

**NEGATIVE FINDING**: low_slow near-ceiling robustness does **NOT** hold across all 3 seeds
-- near-total at seeds 42 and 1 (0.986, 1.000) but collapses to 0.380 at seed=7. By the
stated bar, this result **does not count** as a stable, seed-independent finding -- the
earlier "GRU's low_slow is robustly undetectable by evasion" conclusion (gradient-masking
section above) must be scoped to seed=42 (and partially seed=1), not generalized. noise_match
is similarly unstable and trends toward LESS robustness at seed=7 (0% survive). More broadly,
LORO AUC, held-out AUC, recall@5%FP, and post-attack detection recall all have wide spreads across seeds
(sd comparable to or larger than many of the means) -- this is itself a finding: the deep
models' headline numbers at seed=42 are not representative of a stable expected performance,
they are one draw from a highly seed-sensitive training process.
Source: `figdata13/deep/{cnn,gru,lstm}_seed{1,7}_results.json`, commit `06c564c`.

## What was NOT done (documented, not hidden)

- No post-hoc probability calibration (isotonic/sigmoid) was added to the deep models --
  unrelated to the FP-rate drift (see item 3), this is a genuine remaining difference from
  XGBoost's pipeline. (Addressed as a separate follow-up: see "post-hoc calibration" section.)
- Architecture/hyperparameter search was a small 3-candidate hidden-size sweep per model
  (8/16/32), not an extensive search.
- The gradient-masking checks (budget sweep, SPSA, transfer attack) were run only at seed=42
  -- given the 3-seed instability just found, they have not been repeated at seeds 1/7.

## Commit log for this round (supersedes the earlier, inaccurate "3 commits" count)

Original 4 commits (21 Dec, before this review):
`1717c9d` (CNN), `0a26912` (GRU), `4405c81` (LSTM), `c2a7109` (original check-in).

Review-round commits, in order:
`cf85f41` leakage check (item 1) | `e9e6341` force-add leakage log |
`785d68e` FP wording + CP CIs (item 3) |
`87eee6e` CNN corrected evasion methodology (items 2+5) |
`13cc6c1` GRU corrected evasion methodology (items 2+5) |
`e278d8d` group-ID collision fix (follow-up) |
`eec3f50` LSTM corrected evasion methodology (items 2+5) |
`f0843fe` fair LORO comparison + Wilcoxon (item 2) |
`875c20c` pooled LORO AUC (follow-up) |
`dfe2c45` GRU PGD stronger-attack check (item 4) |
`b0e9fe6` monotone worst-case evasion + gradient-masking checks (follow-up items 1+2) |
`1d242c2` bootstrap CI + Holm correction for LORO comparison (follow-up item 3) |
`4bc5071` CHECKIN update: monotone worst-case + masking verdict |
`cd86193` val-split bugfix (found during item-6 seed aggregation) |
`033d618` archive broken seed=1/7 results (negative finding, excluded from tables) |
`4c20592`/`1cba974` audit: item-4 PGD/masking checks NOT affected by the bugfix |
`18ecfd6` paper-wide audit: bug confined to deep_models.py, no other script affected |
`c5be314` confirm seed=42 never affected |
`36ca6fa`/`424702c` finer budget-sweep curve + 50% crossover (follow-up item 5) |
`06c564c` final 3-seed robustness results (item 6) |
this commit: CHECKIN consolidation, closing step 7's review round.

## Post-hoc calibration (follow-up, NOT in scope of the original review items -- COMPLETE)

Temperature scaling + isotonic calibration fit on the validation split only (no retraining),
selected per model/seed by validation Brier, with a tie-aware threshold re-selection
(descending scan over actual achieved val scores, not an interpolated quantile), for all 3
archs x 3 seeds (9 reconstructions, all determinism-matched). XGBoost untouched (already
isotonic-calibrated in its own pipeline, out of scope here).

**Isotonic won on validation Brier in 9/9 cases** (never temperature scaling):

| arch/seed | val Brier raw->chosen | held-out Brier raw->chosen | fp5 held-out FP before->after | fp5 held-out recall before->after |
|---|---|---|---|---|
| cnn/42  | 0.1231->0.1003 | 0.0848->0.0888 | 0.0003->0.0118 | 0.320->0.350 |
| cnn/1   | 0.0960->0.0896 | 0.0932->0.0932 | 0.0700->0.0700 | 0.547->0.524 |
| cnn/7   | 0.1201->0.0956 | 0.0773->0.0870 | 0.0171->0.0250 | 0.337->0.369 |
| gru/42  | 0.1244->0.1037 | 0.1058->0.1145 | 0.0654->0.0404 | 0.387->0.291 |
| gru/1   | 0.0982->0.0913 | 0.0939->0.0913 | 0.1305->0.0062 | **0.690->0.173** |
| gru/7   | 0.1101->0.0888 | 0.0935->0.1184 | 0.0473->0.0230 | 0.299->0.276 |
| lstm/42 | 0.1177->0.0990 | 0.1013->0.1046 | 0.0437->0.0398 | 0.393->0.370 |
| lstm/1  | 0.1004->0.0934 | 0.1024->0.1028 | 0.0697->0.0549 | 0.385->0.344 |
| lstm/7  | 0.1082->0.0916 | 0.0810->0.0853 | 0.0312->0.0085 | 0.400->0.347 |

Validation Brier improves in all 9 cases (calibration does what it is supposed to do ON the
split it was fit on). **Held-out Brier improves in only 1/9** (gru/1: 0.0939->0.0913), is
essentially unchanged in 1/9 (cnn/1: 0.0932->0.0932), and gets WORSE in 7/9 (cnn/42, cnn/7,
gru/42, gru/7, lstm/42, lstm/1, lstm/7) -- post-hoc calibration fit on val does NOT reliably
generalize to held-out Brier; if anything it more often hurts than helps.

**NEGATIVE FINDING -- held-out AUC changed after calibration in 9/9 cases**, which should be
mathematically impossible for a monotonic transform. **Root cause, corrected after a second
check prompted by advisor review (the first-pass writeup overclaimed out-of-sample clipping
as THE cause; it is a real but minor contributor)**: the chosen calibrator is
`IsotonicRegression(out_of_bounds="clip")` in every case. Its step-function output ties
together many DISTINCT raw scores -- both the few that fall outside the validation range
(clipped to the boundary) and, more importantly, many that fall INSIDE it but land on the
same flat step of the fitted isotonic function. The in-range ties are the larger effect (see
the XGBoost section below, where excluding the out-of-range points barely moves the AUC gap
at all). Three of the 9 deep-model runs show this directly as a THRESHOLD problem rather
than only an AUC one: GRU seed=1's fp1 and fp5 "after" thresholds are IDENTICAL
(0.7466244101524353 for both), because the tie-aware scan has no intermediate achieved value
between them -- the calibrator's plateau structure is too coarse to separate a 1% and a 5%
target; CNN seed=42 and LSTM seed=1's fp1 "after" thresholds both land at `1.000001`
(unreachable), giving val_fp=0 and held-out recall=0, because no achieved calibrated
val-benign value is low enough to hit even the loosest (1%) target without exceeding it by a
large plateau jump. This can shift recall substantially: GRU seed=1 at the 5% FP target is
the worst case, held-out recall collapsing from 0.690 to 0.173 (val FP was badly overshooting
target before calibration at 0.1305 vs the 0.05 target, so some correction was expected, but
the AFTER threshold overshoots in the OPPOSITE direction, val_fp=0.0015 -- a symptom of the
same plateau-granularity instability, not a clean fix).
Full mechanism (corrected) and a minimal reproduction: `figdata13/deep/review/posthoc_calibration_auc_change_explained.md`.

**Conclusion**: post-hoc calibration on this dataset is not a safe, ranking-preserving
operation out of sample for the deep models -- it improves validation-set calibration
(Brier) as expected, but its effect on held-out metrics (Brier, AUC, recall@target) is
inconsistent (sometimes better, sometimes much worse) and driven mainly by isotonic
regression's piecewise-constant (plateau/tie) output, not purely by better threshold
placement. This should not be adopted as a blanket fix for the earlier-reported FP-rate
threshold drift (item 3) without further work (e.g. a calibrator with finer-grained or
smoothed output instead of hard steps).
Source: `figdata13/deep/review/posthoc_calibration.{log,json}`,
`figdata13/deep/review/posthoc_calibration_auc_change_explained.md`.

## Does the isotonic-ties effect also hit the DEPLOYED XGBoost detector? (pre-push check, REVISED)

The deployed XGBoost's headline paper numbers (held-out AUC, recall@1%/5% FP, confusion
counts, operating-point tables) come from **the CALIBRATED score**, not raw: eval_light2.py's
main() computes `p_ho = cal.proba(Xho)` and reports AUC/thresholds/recall from that, with
`K=1` (no debounce) selected for both the fp1 and fp5 operating points in `results2.json`
(`tuned_K: 1` in both), so this check's single-sample (K=1) numbers compare directly to the
paper's. This is correct, intended behavior (the deployed detector IS the calibrated one),
but it means the same isotonic-ties mechanism identified for the deep models (commit
f024e4d) is structurally present here too. Reconstructed deterministically (same deployed
params, seed=42):

- **Determinism**: reconstructed thresholds (0.6334842443466187 at fp1, 0.6334841847419739
  at fp5) and held-out FP rates (0.0064, 0.0442) match `results2.json`'s stored
  `operating_points.fp1/fp5` exactly.
- **CORRECTED MECHANISM (this was wrong in the first pass of this check and in
  posthoc_calibration_auc_change_explained.md -- fixed before push, per advisor review)**:
  the held-out AUC change is NOT primarily caused by out-of-range clipping. Restricting the
  AUC comparison to only the 5284/5313 (99.45%) held-out points that fall INSIDE the
  validation sample's observed raw-score range still shows essentially the same AUC gap
  (raw=0.9426 vs calibrated=0.9406, a 0.0020 drop -- same size as the full-sample drop of
  0.9435 vs 0.9415). **The real mechanism is isotonic regression's piecewise-constant
  (step-function) output: many distinct in-range raw scores land on the same flat step and
  are collapsed to IDENTICAL calibrated values (ties), not only the few out-of-range points.**
  Out-of-range clipping is a real, present, but minor contributor (<0.55% of points), not the
  main driver. The deep-model write-up is corrected to match (see below).
- **The fp1/fp5 threshold anomaly (a direct instance of this ties problem, now in the
  paper's own operating points)**: the fp1 and fp5 thresholds (0.63348424... and
  0.63348418...) differ by only ~6e-8 -- both FP targets' quantile cutoffs landed on
  essentially the SAME isotonic plateau. Their REALISED validation FP rates are 1.16% (at the
  nominal 1% target -- already an 16% relative overshoot) and 6.89% (at the nominal 5%
  target -- a 38% relative overshoot); the corresponding held-out FP rates (0.64%, 4.42%) are
  each undershoots of their own validation-realised rate, consistent with generalization gap
  on top of the plateau imprecision. This is not catastrophic for XGBoost (unlike 3 of the 9
  deep-model cases below) but it is the same granularity problem, present in the live paper
  numbers.
- **Held-out Brier**: raw=0.0954, calibrated=0.0895 -- calibration helps Brier for XGBoost.
- **Recall, compared LIKE-FOR-LIKE at matched held-out FP (via the RAW model's own ROC
  curve, not at mismatched FP levels as the first pass of this check did)**:

  | matched held-out FP | RAW recall at that FP | CALIBRATED recall (paper number) |
  |---|---|---|
  | ~0.0064 (fp1 calibrated operating point) | 0.397 | 0.353 |
  | ~0.0442 (fp5 calibrated operating point) | 0.553 | 0.542 |

  **Corrected verdict (the first pass's "calibration is beneficial, higher recall" claim was
  wrong -- it was comparing recall at two DIFFERENT FP levels, not the same one)**: at a fixed
  held-out FP, the RAW (uncalibrated) score is actually as good or very slightly BETTER than
  the calibrated score for ranking attack vs benign windows at these two cutoffs. Calibration's
  real, verified benefit for XGBoost is a better-scaled validation-to-held-out threshold
  transfer (closer realised-FP-to-target match) and Brier, not better ranking -- the ranking
  (AUC) is, if anything, very slightly worse after calibration, same direction as most of the
  deep-model cases, just much smaller in magnitude here.

**No paper number is changed as a result of this check.** The existing figures (0.9415
calibrated held-out AUC; the fp1/fp5 operating-point tables) are confirmed correct and
reproduced exactly. This check adds the raw-vs-calibrated, matched-FP comparison as new
diagnostic context; it revises nothing silently -- it corrects this check's own first-pass
analysis instead, which is reported rather than hidden.
Source: `figdata13/deep/review/xgb_calibration_audit.{log,json}`, `figdata12/models2/results2.json`.

## Step 7 review round: CLOSED

All 7 original review items (leakage, fair LORO comparison, FP wording, GRU evasion sanity
check, evasion reporting methodology, 3-seed robustness, commit-count fix) plus 6 follow-ups
(pooled LORO, group-ID fix, monotone worst-case + masking checks, bootstrap CI/Holm
correction, paper-wide bug audit, post-hoc calibration) are closed as of this commit. All
numbers in this file come from a script run in this session with raw logs under
`figdata13/deep/` and `figdata13/deep/review/`; every negative/unstable finding (CNN's
statistically-indistinguishable-from-XGBoost LORO performance, the seed-42-only GRU
evasion-robustness finding, the 3-seed instability, the val-split bug) is kept, not
smoothed over. **Repository remains unpushed pending the user's review**, per the standing
instruction for this round.

source: figdata13/deep/{cnn,gru,lstm}{,_seed1,_seed7}_results.json,
figdata13/deep/{cnn,gru,lstm}{,_seed1,_seed7}.log,
figdata13/deep/review/{leakage_check,fair_loro_compare,pooled_loro,gru_pgd_check,
gradient_masking_check,budget_sweep_fine,audit_val_split,posthoc_calibration}.{log,json},
figdata13/deep/review/{paper_numbers_audit,seed42_val_split_check}.md
