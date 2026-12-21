# Why AUC changed after isotonic calibration (it should not have, and the reason matters)

Temperature scaling and isotonic regression are both monotonic transforms of the score, so
ranking -- and therefore AUC -- is guaranteed unchanged ON THE DATA THE TRANSFORM WAS FIT ON
(the validation split). The script asserted this and it was **violated in all 9/9 runs**
(every arch x seed): held-out AUC changed after calibration, not held constant.

## Root cause (confirmed by direct reproduction)

`IsotonicRegression(out_of_bounds="clip")` was the chosen calibrator in all 9/9 cases
(it always beat temperature scaling on validation Brier). `clip` means any held-out raw
probability ABOVE the validation sample's observed maximum (or BELOW its minimum) is mapped
to the SAME boundary calibrated value as that maximum/minimum -- collapsing what were
distinct, correctly-ordered raw scores into TIES. Reproduced directly:

```
val (x): [0.1, 0.3, 0.5, 0.7, 0.9]           y: [0, 0, 1, 1, 1]
held-out (x): [0.05, 0.92, 0.97, 0.99]  -- 3 of these exceed val's max (0.9)
calibrated:    [0.0,  1.0,  1.0,  1.0]  -- the three above-max points are now IDENTICAL
```

Isotonic regression's monotonicity guarantee is a property of the FITTED STEP FUNCTION on
its own training domain; it says nothing about preserving order among OUT-OF-SAMPLE points
that fall outside that domain (they are not "ranked" by the fit at all, just clamped to an
edge value). Held-out windows routinely produce raw probabilities outside the validation
split's observed range (different recordings, different attack-type mix, a different random
sample of ~3000-3600 windows vs ~3000-4900 held-out windows) -- so some fraction of held-out
points get tied together regardless of their true original ranking, which changes AUC
whenever tied points have different true labels. This is a well-known, textbook limitation of
isotonic regression as a POST-HOC recalibrator applied out of sample -- not a coding bug in
`posthoc_calibration.py`, and not something temperature scaling would have caused (which this
script would have used instead had isotonic not won on validation Brier every time).

## Consequence for the review task

The task's premise ("AUC should be unchanged") is correct for the common case where
calibration is evaluated in-sample or where out-of-range clipping is rare/negligible; here it
is **not** negligible -- it happened in all 9/9 runs, sometimes with a large effect on
downstream recall (e.g. GRU seed=1, fp5: held-out recall collapsed from 0.690 to 0.173 after
recalibration, driven by this exact clipping/tie mechanism interacting with the tie-aware
threshold selection). This is reported as a genuine negative finding about post-hoc isotonic
calibration on this dataset, not smoothed over or hidden: **post-hoc calibration here is not
a safe, ranking-preserving operation out of sample**, and the before/after held-out recall
numbers in `posthoc_calibration.json` must be read with this caveat -- a change in recall at
a given FP target can be a real effect of better threshold placement, or an artifact of
isotonic's edge-clipping, and the two are not separated in this script.
