# Why AUC changed after isotonic calibration (it should not have, and the reason matters)

**Revised after advisor review, before push** -- the first version of this file overclaimed
out-of-range clipping as THE cause. A direct follow-up test (isolating in-range held-out
points only) shows clipping is a real but minor contributor; the dominant cause is isotonic
regression's piecewise-constant (step-function/plateau) output tying together many DISTINCT
IN-RANGE scores, not just the few out-of-range ones. This file is corrected below.

Temperature scaling and isotonic regression are both monotonic transforms of the score, so
ranking -- and therefore AUC -- is guaranteed unchanged ON THE DATA THE TRANSFORM WAS FIT ON
(the validation split). The script asserted this and it was **violated in all 9/9 runs**
(every deep-model arch x seed), and in the deployed XGBoost too (see
`figdata13/deep/review/xgb_calibration_audit.{log,json}` and `CHECKIN_step7.md`'s XGBoost
section): held-out AUC changed after calibration, not held constant.

## Root cause (corrected)

`IsotonicRegression(out_of_bounds="clip")` was the chosen calibrator in all 9/9 deep-model
cases (it always beat temperature scaling on validation Brier) and in the XGBoost case.
There are TWO distinct ways isotonic ties held-out scores together, and the first pass of
this file only identified the smaller one:

1. **Out-of-range clipping (minor contributor)**: any held-out raw probability ABOVE the
   validation sample's observed maximum (or BELOW its minimum) is mapped to the SAME boundary
   calibrated value -- collapsing distinct, correctly-ordered raw scores into ties. Minimal
   reproduction:
   ```
   val (x): [0.1, 0.3, 0.5, 0.7, 0.9]           y: [0, 0, 1, 1, 1]
   held-out (x): [0.05, 0.92, 0.97, 0.99]  -- 3 of these exceed val's max (0.9)
   calibrated:    [0.0,  1.0,  1.0,  1.0]  -- the three above-max points are now IDENTICAL
   ```
   For XGBoost, only 29/5313 (0.55%) held-out points fall outside the validation range.

2. **In-range plateau ties (the dominant contributor, confirmed empirically)**: isotonic
   regression's fitted function is a non-decreasing STEP function -- entire ranges of raw
   score, even ones fully inside the validation sample's observed range, can map to the exact
   same flat step. Verified directly for XGBoost: restricting the held-out AUC comparison to
   ONLY the 5284/5313 (99.45%) in-range points still shows essentially the same AUC drop
   (raw=0.9426 vs calibrated=0.9406, a 0.0020 gap) as the full sample (raw=0.9435 vs
   calibrated=0.9415, also a 0.0020 gap) -- excluding the out-of-range points barely changes
   the effect size, so clipping cannot be the main driver; the ties must be happening mostly
   among in-range points landing on the same plateau.

   Three of the 9 deep-model runs show this directly as a THRESHOLD problem, not just an AUC
   one -- all from `figdata13/deep/review/posthoc_calibration.json`:
   - **GRU seed=1**: the tie-aware threshold chosen for the fp1 (1%) and fp5 (5%) targets is
     IDENTICAL (0.7466244101524353 for both) -- there is no achieved calibrated val-benign
     value between the two targets' feasible regions, so the same plateau boundary answers
     both.
   - **CNN seed=42** and **LSTM seed=1**: the fp1 (1%) threshold lands at `1.000001`
     (unreachable), giving val_fp=0 and held-out recall=0 -- the lowest achievable FP via any
     real calibrated value already exceeds 1% by a large plateau jump, so the tie-aware scan
     cannot satisfy the target at all and falls through to an unreachable sentinel.
   - The same anomaly appears in the deployed XGBoost's own paper numbers: the fp1 and fp5
     operating-point thresholds in `figdata12/models2/results2.json` differ by only ~6e-8
     (0.63348424... vs 0.63348418...) -- both nominal FP targets' quantile cutoffs landed on
     the same isotonic plateau, and their realised validation FP rates (1.16%, 6.89%) both
     overshoot their nominal targets (1%, 5%) by double-digit relative margins.

Isotonic regression's monotonicity guarantee only holds with respect to its own fitted step
function; it says nothing about preserving a FINE-GRAINED ranking among points that happen to
land on the same step, whether those points are in-range or clipped out-of-range. This is a
well-known, textbook limitation of isotonic regression as a post-hoc recalibrator with a
modest-sized calibration set (thousands, not millions, of validation points here) -- not a
coding bug in `posthoc_calibration.py` or `xgb_calibration_audit.py`, and not something
temperature scaling (a smooth, continuous transform) would have caused.

## Consequence for the review task

The task's premise ("AUC should be unchanged") is correct for the common case where
calibration is evaluated in-sample, or where the calibration set is large/fine-grained enough
that isotonic's steps are effectively continuous; here it is **not** negligible -- it
happened in all 9/9 deep-model runs and in XGBoost's own deployed numbers, sometimes with a
large effect on downstream recall (e.g. GRU seed=1, fp5: held-out recall collapsed from 0.690
to 0.173 after recalibration, driven by this plateau/tie mechanism interacting with the
tie-aware threshold selection). This is reported as a genuine negative finding about post-hoc
isotonic calibration on this dataset, not smoothed over or hidden: **post-hoc calibration
here is not a safe, ranking-preserving operation out of sample**, and the before/after
held-out recall numbers in `posthoc_calibration.json` and `xgb_calibration_audit.json` must
be read with this caveat -- a change in recall at a given FP target can be a real effect of
better threshold placement, or an artifact of isotonic's plateau structure, and the two are
not separated in either script. For XGBoost specifically, a like-for-like (matched held-out
FP) recall comparison shows the raw, uncalibrated score is actually as good or very slightly
BETTER for ranking than the calibrated one -- calibration's genuine, verified benefit there
is Brier and threshold-to-target accuracy, not ranking.
