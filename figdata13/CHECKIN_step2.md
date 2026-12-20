# CHECK-IN step 2 — ML eval extras (existing data, rebuilt seed 42, no leakage)

source: figdata13/extras/ml_extras.log + figdata13/extras/hyperparams.md  (commit d50433c)

- Held-out PR-AUC (average precision) | Brier (attack prevalence 0.353):
  - RandomForest  PR-AUC 0.886 | Brier 0.083
  - XGBoost       PR-AUC 0.870 | Brier 0.090   (deployed)
  - LogisticReg   PR-AUC 0.777 | Brier 0.126

- Deployed XGBoost calibration (held-out): Brier 0.0895 (val isotonic 0.0956) -> calibration
  holds out-of-sample; one sparse low-count bin, curve otherwise ~diagonal.

- McNemar exact (cross-channel vs learned ML, same 30 full-stack trials):
  contingency n11=7 n10=0 n01=23 n00=0 -> discordant b=0 / c=23
  exact 2-sided p = 2.38e-7 ; continuity-corrected chi2 = 21.04 (df=1)
  => cross-channel detects strictly more (23 ML-missed caught, 0 reverse); significant.

- Trial-level bootstrap 95% CI (n=30, B=10000) agrees with Clopper-Pearson:
  ML 7/30 boot[0.100,0.400] (CP[0.099,0.423]); cross & interlock 30/30 boot[1,1].

- Recording-level bootstrap 95% CI, held-out recall @5% FP (B=5000; wider than row-level, correct):
  RF 0.645 [0.522,0.770] ; XGB 0.542 [0.398,0.685] ; LR 0.552 [0.360,0.742].

- Detection latency median / P95 / P99 (s):
  learned ML (when alarmed, n=7)  10.0 / 28.6 / 32.9   <- P99 > 22 s overflow => NOT time-critical
  cross-channel (n=30)            4.0 / 5.0 / 5.0
  interlock trip physical (n=30)  18.3 / 21.6 / 22.0   <- hard real-time backstop

- Hyperparameters + seeds dumped to figdata13/extras/hyperparams.md.
  NOTE for reproducibility: venv sklearn is a 1.10 dev build (LogReg 'C' deprecation warning,
  same result via alpha=1/C) -> pin sklearn in the repro package (step 6).
