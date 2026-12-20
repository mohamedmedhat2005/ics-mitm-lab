# CHECK-IN step 1 — data-integrity checks (from existing figdata12, no new runs)

source: figdata13/integrity/integrity_checks.log  (commit 63c31e6)

1a. Held-out confusion counts, 5% FP, K=1 (scored rows 5313; attack 1875, benign 3438):
  - XGBoost:      TP=1017 FP=152 FN=858 TN=3286  (recall 0.542, precision 0.870)
  - RandomForest: TP=1213 FP=180 FN=662 TN=3258  (recall 0.647, precision 0.871)
  (corrected paper_numbers.md 9b: exact FP is 152/180, not the earlier rounded 151/179)

1b. LORO auc_n=50 vs 109 recordings — NOT a subsample, no fix needed.
  loro_cv loops all 109 recordings (strict). AUC needs both classes in the held-out recording:
  50 attack recordings are two-class (they carry a benign learn-phase prefix) -> 50 AUC-defined
  folds (=auc_n); 59 pure-benign recordings are single-class -> AUC undefined there (still trained
  on every other fold, still F1-scored).

1c. No leakage in Part-B adversarial training — CONFIRMED.
  Content md5 intersection(train, held-out) = 0 files (filename collisions are reused rep numbers
  across two independent collection runs; same-named files differ in content). Adversarial
  examples derive ONLY from train core (adv_evasion.py:194-202); held-out never trained on.

1d. Latency = two distinct measurements — CONFIRMED (code + json).
  single-row predict() x200: XGB p50 0.345 ms / RF 74.4 ms.
  batched predict() whole held-out x5: XGB 1.35M rows/s / RF 65.7k rows/s.
