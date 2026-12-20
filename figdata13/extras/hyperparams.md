# Phase 2.7 hyperparameters & seeds (for reproducibility)

- global seed: 42 (numpy default_rng, sklearn random_state, xgboost seed)
- features (13): ['level', 'pump', 'valve', 'setpoint', 'latch', 'heartbeat', 'redundant', 'dlevel', 'hb_inc', 'resid', 'abs_resid', 'phys_viol', 'hb_frozen']
- no-heartbeat ablation drops: heartbeat, hb_inc, hb_frozen
- FP operating targets: [0.01, 0.05] ; debounce K grid: [1, 2, 3]
- overflow margins (s): {'rise_start': 8.5, 'cross_100cm': 22.0, 'clamp_120cm': 32.0}
- calibration: isotonic vs sigmoid chosen by validation Brier
- core/val split: stratified by (kind,atype) at recording level, val_frac=0.3, seed 42

## selected best params (GroupKFold AUC on train) + deployed thresholds

### LogisticRegression
- params: {'C': 1.0}
- cv AUC: 0.8781 +/- 0.0181
- calibration: isotonic
- threshold @5% FP: 0.5674
- fp1: threshold 0.6333, tuned K 1
- fp5: threshold 0.5674, tuned K 1

### RandomForest
- params: {'n_estimators': 300, 'max_depth': 8, 'min_samples_leaf': 20}
- cv AUC: 0.9317 +/- 0.0371
- calibration: isotonic
- threshold @5% FP: 0.6644
- fp1: threshold 0.7115, tuned K 1
- fp5: threshold 0.6644, tuned K 1

### XGBoost
- params: {'n_estimators': 300, 'max_depth': 2, 'learning_rate': 0.1, 'subsample': 0.8, 'colsample_bytree': 0.8, 'min_child_weight': 1, 'reg_lambda': 1.0}
- cv AUC: 0.9297 +/- 0.0310
- calibration: isotonic
- threshold @5% FP: 0.6335
- fp1: threshold 0.6335, tuned K 1
- fp5: threshold 0.6335, tuned K 1
