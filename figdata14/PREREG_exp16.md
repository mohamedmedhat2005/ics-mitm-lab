# PREREG -- Experiment 16: learned detectors RETRAINED with the off-path reading x_r
Pre-registration (Phase 2.9, reviewer item 16; also closes reviewer item 15). OFFLINE
re-analysis of existing recordings; NO new live Docker campaign. Written BEFORE any training
run. No commit, no push. Does not touch the deployed detector (analysis/phase27/eval_light*.py,
live_detectors.py, exported model), figdata12 results, plc_server.py, docker-compose, certs/, or
any tag.

## Motivation
The deployed LR/RF/XGB (analysis/phase27/eval_light.py) use operator-channel features only. Under
the adaptive attack (multi_reg/hb_perfect/poll_sync) the operator view AND the network reg6
(`redundant`) are both spoofed, so the cross-channel residual collapses and the deployed XGBoost
detects 0/300 at its 5% validation-FP operating point (analysis/phase29/STEP5_REPORT.md). Item 16
asks whether RETRAINING the learned models with the ARP-immune off-path reading x_r (PLC-loopback
max(reg0,reg6)) and its rate dx_r as added features restores detection, benchmarked against one
strong baseline plus the untrained cross-channel rule and a physics-observer negative contrast.

## FEASIBILITY NOTE (data availability -- fixed before any run)
x_r is NOT present in the figdata12 153-recording corpus (operator-vantage collector logs; 0
ground files; its `redundant` column is reg6-over-the-network, spoofable by multi_reg, NOT the
loopback off-path channel). The ARP-immune x_r exists only as per-trial ground_<t>.csv in the
live campaigns. Therefore Exp16 trains OFFLINE on the x_r-bearing corpus (Option A, approved):
  adaptive attack : figdata13/n100 (multi_reg, 100) + figdata14/n100_hb_perfect (100)
                    + figdata14/n100_poll_sync (100)                         = 300 attack trials
  benign          : figdata13/soak (30 episodes)
  out-of-sample   : figdata13/live (30 atk / 10 ben / 5 imp)
The figdata12 153-recording LORO/held-out split CANNOT carry x_r without re-collection (a live
campaign), so Exp16 uses a profile-based split (below) and REUSES the deployed 5%-FP calibration
PROTOCOL. The figdata12 deployed numbers are cited only as the OPERATOR-ONLY REFERENCE; they are
NOT retrained or altered.

## Models (retrained from scratch; same families + GRIDS as deployed)
LR (StandardScaler + LogisticRegression, class_weight=balanced), RandomForest, XGBoost, reusing
analysis/phase27/eval_light.py make_model() + GRIDS + GroupKFold(5) hyperparameter selection
(grouped by trial). Two feature sets per model:
  O   = level, pump, valve, setpoint, latch, redundant, dlevel, hb_inc, resid, abs_resid,
        phys_viol, hb_frozen     (operator channel; RAW heartbeat EXCLUDED -- its absolute value
        identifies the session; hb_inc/hb_frozen derived increments are kept)
  O+R = O + x_r + dx_r           (x_r = off-path loopback level; dx_r = x_r.diff(), the rate)
Feature engineering per trial: dlevel=level.diff, hb_inc=heartbeat.diff, resid=level-redundant,
abs_resid=|resid|, phys_viol=(pump==1 & dlevel<=0), hb_frozen=(hb_inc<=0), dx_r=x_r.diff.
x_r is merged into each operator trial by pandas merge_asof(direction="backward", tolerance=1.0s)
so NO row uses a FUTURE off-path sample (no look-ahead leakage).

## Split (per-trial grouping; fixed before any run)
Leave-one-attack-profile-out (LOPO): train on 2 adaptive profiles, test on the 3rd; rotated over
all 3 -> 300 held-out attack-trial decisions pooled. Within each training pair:
  - attack rows (label 1): trials 1-70, t_rel in [onset+grace, trip)  (onset=8.0s, grace=2.0s)
  - benign TRAIN rows (label 0): trials 1-70 pre-onset (t_rel<8) + soak episodes 0-9
  - benign VAL rows (threshold calibration): trials 71-100 pre-onset + soak episodes 10-19
  - benign TEST (FP): soak episodes 20-29, plus the 15 live ben/imp trials (out-of-sample)
No trial contributes rows to both training and its own held-out test. Model selection groups by
trial so no trial spans a GroupKFold fold boundary.

## Calibration (identical protocol to the deployed models)
threshold = quantile(validation-benign scores, 1 - 0.05) clipped to [1e-6, 1-1e-6]
          = eval_light2.threshold_at_fp(val_benign, 0.05)    [5% validation-benign FP].
Applied to O, O+R, CUSUM, and the cross-channel rule alike. NOTE: the deployed pipeline also
fits a sigmoid/isotonic probability calibrator before thresholding; that transform is MONOTONIC,
so a quantile-based 5%-FP threshold yields IDENTICAL alarm decisions with or without it. Exp16
applies threshold_at_fp directly to raw predict_proba (documented equivalence), keeping the
script independent of the deployed modules.

## Baselines
PRIMARY (strong): CUSUM sequential-change detector on the cross-channel residual r_t = x_r - x_o,
  one-sided high: S_t = max(0, S_{t-1} + (r_t - k)); alarm when S_t > h; K=1. The slack k is set
  from the benign residual (k = benign_mean + benign_std, reported), and h is calibrated to the
  SAME 5% benign-trial FP budget (h = quantile of per-benign-trial max S_t at 1-0.05). Doubles as
  the Experiment 15 slow-drift defense.
CONTRAST (negative, reported AS-IS, NOT tuned): first-order plant-model (observer/Kalman-style)
  one-step residual on the off-path channel, resid_t = x_r[t] - clip(x_r[t-1] + 2*g_pump[t-1]
  - 1*g_valve[t-1], 0, 120), same plant model + true-valve reconstruction as
  analysis/phase29/model_baseline.py (validated for multi_reg's continuous forcing). Expected
  near-blind: a physically-consistent FDI drives the TRUE command, so an observer fed the true
  command predicts the true level and the residual stays ~0. Threshold at the same 5% benign FP.
DETERMINISTIC REFERENCE (untrained): cross-channel rule x_r - x_o > 5 cm, K=1.

## Evaluation protocol & primary outcomes
Per learned model x feature set, and per baseline:
  - held-out attack recall @ 5% val-FP, k/n with Clopper-Pearson 95% CI (timely = first alarm at
    or after onset=8s; strict = before the recorded trip, reported beside it);
  - LOPO AUC (threshold-independent), per-row on the held profile, mean +/- sd over the 3 folds;
  - benign FP: pre-attack windows + soak-test (20-29) + the 15 live ben/imp trials;
  - detection latency after onset (median / p95) and lead time (trip - alarm).
Paired contrasts: O -> O+R (channel effect) and O+R -> rule (detector effect), McNemar + trial
bootstrap CI, as in analysis/phase29/matched_channel_comparison.py.

## Comparison table (the deliverable)
| detector             | recall@5%FP (CP CI) | LOPO AUC | benign FP | latency (median) |
|----------------------|---------------------|----------|-----------|------------------|
| LR  O  / LR  O+R      |                     |          |           |                  |
| RF  O  / RF  O+R      |                     |          |           |                  |
| XGB O  / XGB O+R      |                     |          |           |                  |
| cross-channel rule   | (untrained x_r-x_o>5, K=1)                                      |
| CUSUM(x_r - x_o)     | (strong baseline)                                              |
| observer residual    | (negative contrast; expected near-blind)                       |
| figdata12 deployed   | (operator-only REFERENCE, cited not retrained: XGB 0/300)      |

## Item 15 (slow-drift defense): SAME CUSUM on the Experiment 14 drift arms
Apply the identical calibrated CUSUM (k, h fixed from the Exp16 benign soak at 5% FP) to the
Experiment 14 drift arms (figdata14/exp14_drift_0.5_* and _drift_1.0_*), scoring the per-trial
cross-channel residual r_t = x_r_eff - x_o from ticks_<t>.csv (the slowly-growing signal the
fixed tau=5 rule is slowest on). Report, per drift rate: CUSUM detection k/30 and latency vs the
fixed-threshold rule (residual>5, K=1) detection k/30 and latency; and benign FP on the Exp14
benign_ctrl arm (30 trials, no attack) for both. Hypothesis: CUSUM alarms EARLIER on the slow
drift while holding the 5% FP budget.

## Honesty / scope
OFFLINE only; reads existing figdata13/14 recordings; writes new outputs ONLY under
figdata14/exp16/. Every number from a script run in-session with raw per-trial logs; ALL negative
results kept and reported as-is -- including the observer blind spot and, if O+R still loses to
the untrained cross-channel rule, that is reported plainly.
