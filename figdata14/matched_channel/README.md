# Matched-channel comparison — results and provenance

Generator: `analysis/phase29/matched_channel_comparison.py`
Environment: xgboost 3.5.0 / scikit-learn 1.10.0 (project `xgbvenv`).
Metric below = **timely detections out of 300** (operator-only `O` -> operator + off-path
`x_r`), summed over the three attack profiles, 100 trials each. "timely" = alarm after onset
and before the interlock trip, or in a trial with no recorded trip time; "strict" needs a
recorded trip time (296 of 300 trials have one).

| file | configuration | LR seed 42 | XGBoost seed 42 | rule (x_r - x_o > 5) |
|---|---|---|---|---|
| `results_v2.json` | backward align, no shared rec. (**PRIMARY**) | 102 -> 204 | 200 -> 224 | 297 (strict 295 of 296) |
| `v2_shared.json` | backward, shared recordings | 162 -> 296 | 178 -> 223 | 297 (strict 295 of 296) |
| `v2_nearest.json` | nearest, no shared rec. | 102 -> 212 | 200 -> 225 | 297 (strict 295 of 296) |
| `v1_reproduced.json` | nearest, shared rec. (reproduces original) | 162 -> 298 | 189 -> 225 | 297 (strict 295 of 296) |
| `results.json` | **SUPERSEDED** original (pre-review script) | 162 -> 298 | 189 -> 225 | 297 (no strict field) |

## `results.json` is SUPERSEDED — do not cite it

`results.json` was produced by the pre-review version of the script. An external review found
two issues in that version:

1. **Look-ahead in the off-path alignment.** `x_r` was merged onto the operator stream with
   `pandas.merge_asof(direction="nearest")`, which can attach a *later* off-path reading to an
   earlier operator sample. The corrected script uses `direction="backward"`, so no sample ever
   uses a future reading.
2. **Trials 71-100 of the training profiles were double-used.** They contributed attack rows to
   the model's training set *and* their benign (pre-onset) rows to the threshold-setting set.
   The corrected script makes trials 71-100 **threshold-only** (no training rows), so the
   threshold is set on data the model was not trained on.

A third reporting change: an alarm was previously labelled "pre-trip" even in trials with no
recorded trip time. The metric is now "timely" (before the trip, or no recorded trip time)
with a strict count reported beside it.

The corrected **primary** result is `results_v2.json` (backward align, no shared recordings).
`v1_reproduced.json` runs the corrected script with `--align nearest --shared-recordings` and
reproduces the old `results.json` headline exactly (LR 162 -> 298, XGBoost seed 42 189 -> 225),
confirming that the only differences are the two documented fixes and not an environment change.

`results.json` is kept, unchanged, only as the audit trail for what was published before the
review. Every document now cites the corrected numbers; see
`analysis/phase29/FINAL_REPORT_phase29.md` (CORRECTION 2026-12-24).

## Reproduce

```
python3 analysis/phase29/matched_channel_comparison.py figdata14/matched_channel/results_v2.json
python3 analysis/phase29/matched_channel_comparison.py figdata14/matched_channel/v2_shared.json   --shared-recordings
python3 analysis/phase29/matched_channel_comparison.py figdata14/matched_channel/v2_nearest.json  --align nearest
python3 analysis/phase29/matched_channel_comparison.py figdata14/matched_channel/v1_reproduced.json --align nearest --shared-recordings
```

(Run with the `xgbvenv` interpreter, which carries xgboost and scikit-learn. XGBoost counts may
differ by a few trials across library versions; the numbers above are exact on 3.5.0 / 1.10.0.)
