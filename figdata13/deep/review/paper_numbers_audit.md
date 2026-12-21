# Audit: does the val-split group-ID bug (found in deep_models.py's seed=1/7 runs) touch any paper number?

The bug (fixed in commit `cd86193`) was: `make_windows(df, split_tag="train")` prefixes
every window's group id as `"train_<rec>"`, but `main()`'s val-split mapping compared this
against BARE `val_recs` (`np.isin(gtr_w, list(val_recs))`), so the comparison silently found
zero matches whenever `split_tag` was used. This can only happen where BOTH (a) a window-level
group-id array built by `make_windows()` AND (b) a *separate* bare recording set from
`stratified_core_val()` are compared via `np.isin`. That exact pattern exists in exactly one
place: `deep_models.py`'s `main()` (and is correctly bare-vs-bare, hence unaffected, in
`gru_pgd_check.py` / `gradient_masking_check.py` / `pooled_loro.py` / `leakage_check.py` /
`audit_val_split.py`, already verified empirically in commit `4c20592`).

Checked every other script in `analysis/phase27/` that calls `stratified_core_val()`:

| script | uses `make_windows`/`split_tag`? | how core/val masks are applied | verdict |
|---|---|---|---|
| `eval_light2.py` (XGBoost/RF/LR operating points, LORO, confusion matrix, PR-AUC) | NO | `core_m, val_m, _ = el.stratified_core_val(...)`; `Xc = train[FEAT].values[core_m]` -- **direct row-level boolean mask**, no group-id array, no `np.isin` (line 249-252) | **NOT AFFECTED** (bug requires a prefixed group-id array that doesn't exist in this file at all) |
| `adv_evasion.py` (Part A/B evasion) | NO | same direct row-level mask pattern (line 176-178) | **NOT AFFECTED** |
| `live_detectors.py` (live scoring detector build) | NO | same direct row-level mask pattern (line 45-47) | **NOT AFFECTED** |
| `fullstack_score_ml.py` (full-stack ML detector, used by the n=100 headline campaign) | NO | same direct row-level mask pattern (line 42-44) | **NOT AFFECTED** |
| `analyze_soak.py` (soak test) | NO | same direct row-level mask pattern (line 79-81) | **NOT AFFECTED** |
| `write_checkin_n100.py` (n=100 headline campaign write-up) | NO (greps clean for `make_windows`/`stratified_core_val`/`split_tag`) | consumes `fullstack_score_ml.py`'s already-unaffected detector; no independent split logic | **NOT AFFECTED** |
| `analyze_live.py` | NO (greps clean) | n/a | **NOT AFFECTED** |
| `deep_models.py` `main()` (CNN/GRU/LSTM final fit + threshold + held-out + evasion) | YES, `split_tag="train"`/`"heldout"` (lines 401-402) vs BARE `val_recs` (line 438, pre-fix) | `is_val_w = np.isin(gtr_w, list(val_recs))` -- **prefixed array vs bare set, broken pre-fix** | **AFFECTED** (only the seed=1/7 runs made with the already-committed `split_tag` fix, before commit `cd86193`; seed=42's stored results were generated with the OLD bare `make_windows()`, before `split_tag` existed, so they were never exposed to this mismatch) |

## Conclusion

Only `deep_models.py`'s own `main()` was ever exposed to this bug, and only for runs made
*after* the group-ID prefix fix (`e278d8d`) and *before* the val-split fix (`cd86193`) --
i.e. the first seed=1/7 re-run attempt, already archived as
`figdata13/deep/review/broken_val_split_bug/` and excluded from every table. No number
already reported for XGBoost/RF/LR (eval_light2.py), Part A/B evasion (adv_evasion.py), the
n=100 headline campaign, the soak test, or live/full-stack scoring is affected -- none of
those scripts build a window-level group-id array at all, so the specific mismatch that
caused the bug cannot occur in them. No re-run is needed for any of those numbers; this is
a code-inspection audit (grep evidence above), not a new measured result, so nothing here
overwrites or recomputes a previously reported figure.
