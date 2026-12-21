# Confirmation: the original seed=42 CNN/GRU/LSTM runs were never affected by the val-split bug

Reconstructed each architecture deterministically (seed=42, stored hidden size, 15 final
epochs) and reproduced its exact val-split and threshold:

| arch | val windows | val benign windows | threshold (fp5) | realised val FP | used 0.5 fallback? |
|---|---|---|---|---|---|
| CNN  | 3474 | 2114 | 0.9080 | 0.0501 | **No** |
| GRU  | 3474 | 2114 | 0.8154 | 0.0700 | **No** |
| LSTM | 3474 | 2114 | 0.8295 | 0.0501 | **No** |

All three reconstructed thresholds match the stored `figdata13/deep/{cnn,gru,lstm}_results.json`
values exactly, and all three have a healthy, non-empty validation split with a realised FP
rate close to the 5% target. **No re-run is needed for the seed=42 results** -- they were
generated with the OLD, unprefixed `make_windows()` (before the group-ID `split_tag` fix,
commit `e278d8d`), so they were never exposed to the bare-vs-prefixed mismatch that only
affected the FIRST seed=1/7 re-run attempt.

Source: `figdata13/deep/review/audit_val_split.json` (CNN, GRU already recorded there) and
this check's direct reconstruction for LSTM (same method, `audit_val_split.audit_one("lstm",
"figdata13/deep/lstm_results.json", ...)`), run standalone, output above.
