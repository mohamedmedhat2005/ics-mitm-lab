# CHECK-IN step 7 — Deep-learning comparison (1D-CNN, GRU, LSTM) vs XGBoost

Same leakage-free protocol as the light models: windowed (W=10 samples, ~10s) over
FEAT_FULL, GroupKFold(5) selection, STRICT 109-fold LORO over ALL train recordings,
threshold at 1%/5% FP on a held-out core/val split, evaluated ONCE on held-out, then the
SAME Part-A white-box constrained evasion (16 physically-bounded knob combos) at the 5% FP
point. No post-hoc calibration layer applied to the deep models (documented difference from
the isotonic-calibrated XGBoost). Keep ALL negatives.

| | XGBoost (reference) | 1D-CNN | GRU | LSTM |
|---|---|---|---|---|
| LORO AUC (n=50/109 two-class folds) | 0.85 ± 0.18 | 0.713 ± 0.375 | 0.416 ± 0.453 | 0.639 ± 0.405 |
| Held-out AUC | ~0.94 | **0.949** | 0.909 | 0.931 |
| Recall @ 5% FP (held-out) | ~0.55-0.65 (RF 0.647 best) | 0.319 | 0.387 | **0.393** |
| Held-out FP @ "1%" target (k/n, CP95%) | 22/3438=0.0064 [0.0040,0.0097] | 0/3042=0.0000 [0.0000,0.0012] | 74/3042=0.0243 [0.0191,0.0304] | 73/3042=0.0240 [0.0189,0.0301] |
| Held-out FP @ "5%" target (k/n, CP95%) | 152/3438=0.0442 [0.0376,0.0516] | 1/3042=0.0003 [0.0000,0.0018] | 199/3042=0.0654 [0.0569,0.0748] | 133/3042=0.0437 [0.0367,0.0516] |
| hb_perfect recall @5%FP | 0.36 (XGB, cf. earlier round) | 0/392=0.000 | 0/392=0.000 | 0/392=0.000 |
| multi_reg recall @5%FP | n/a (not separately reported before) | 0/373=0.000 | 0/373=0.000 | **139/373=0.373** |
| Evasion recall (Part-A, same attack) | 0.000 (fully evaded) | **0.000** | **0.250** (469/1875) | **0.000** |

## Honest conclusions
1. **None of the three deep models outperforms XGBoost** on this dataset (12,617 train rows,
   44 held-out recordings). Recall@5%FP tops out at 0.393 (LSTM) vs XGBoost/RF's 0.55-0.65.
   This is expected for a tabular/structured-sensor problem at this data scale -- tree
   ensembles generalize better from few hundred recordings than a from-scratch sequence net.
2. **LORO variance is much higher for all three deep models** (sd 0.38-0.45) than for
   XGBoost (sd 0.18). GRU's LORO AUC (0.416) is close to random; some individual
   leave-one-out folds are presumably near-degenerate for a freshly-initialized small net
   trained for only 8 epochs on ~108 recordings' worth of windows.
3. **FP-rate THRESHOLD DRIFT between val and held-out, for every model, in BOTH directions**
   (CORRECTED wording -- an earlier version of this check-in wrongly attributed this to a
   "missing calibration layer"; that is not the mechanism: calibration, whether isotonic or
   sigmoid, is a MONOTONIC transform, so a quantile-based threshold selects the identical set
   of held-out rows whether it is set on raw or calibrated scores -- calibration cannot change
   where a quantile falls. The real cause is that each model's benign-score DISTRIBUTION shifts
   differently between the VAL split, used to pick the threshold, and the HELD-OUT split,
   different recordings entirely):
   - XGBoost @5%: observed 4.42% [3.76,5.16] -- CI contains the 5% target, drift is small.
   - LSTM @5%: observed 4.37% [3.67,5.16] -- CI contains the 5% target, drift is small.
   - GRU @5%: observed **6.54% [5.69,7.48]** -- CI EXCLUDES the 5% target, a real and sizeable
     liberal drift (more false alarms than intended).
   - CNN @5%: observed **0.03% [0.00,0.18]** -- CI excludes the 5% target on the OTHER side
     (far too conservative; CNN's val-quantile threshold barely ever fires on held-out benign
     windows, which also helps explain its low attack recall at the same nominal "5%" point).
   This is reported as a genuine held-out/validation generalization-gap effect per model, not
   as a calibration defect to be fixed by adding a calibration layer.
4. **Evasion**: CNN and LSTM are FULLY evaded (0/1875), same as XGBoost, by the identical
   16-knob physically-bounded perturbation (median 2 knobs). GRU is the one exception:
   469/1875 (25%) of attack windows STILL triggered an alarm under evasion, concentrated in
   low_slow (96.1%) and noise_match (35.2%) -- poll_sync/multi_reg/hb_perfect were still
   fully evaded (0/0 for GRU too). This is reported as-is, NOT claimed as proven robustness:
   it may reflect the GRU's recurrent state retaining slow-onset dynamics the 4 knobs don't
   fully erase, or it may be an artifact of this one training run (no repeated-seed runs were
   done to check stability of this finding -- a limitation of this round).
5. **hb_perfect (the stealthiest attack type) is missed by ALL THREE deep models at 0/392**,
   same as it is one of the hardest types for XGBoost (recall 0.36 in the earlier round) --
   consistent story across architectures: the heartbeat-matching attack is the hardest case
   for every detector tried so far, tree-based or deep.
6. **No RAM/OOM issues**: all three models trained to completion; available RAM stayed
   >=11 GB throughout (started ~12GB, 15Gi total + 8Gi swap never touched). No epoch-level
   abort was triggered.

## What was NOT done (documented, not hidden)
- No repeated runs with different seeds to check run-to-run variance of the GRU's partial
  evasion-resistance finding, or of the LORO AUC instability generally -- time budget.
- No post-hoc probability calibration (isotonic/sigmoid) was added to the deep models, so
  their FP rates at nominal 1%/5% targets are NOT as tightly controlled as XGBoost's.
- Architecture/hyperparameter search was a small 3-candidate hidden-size sweep per model
  (8/16/32), not an extensive search -- a larger net or different window length (W) might
  change the comparison, but was out of scope for this round's time budget.

source: figdata13/deep/{cnn,gru,lstm}_results.json, figdata13/deep/{cnn,gru,lstm}.log
