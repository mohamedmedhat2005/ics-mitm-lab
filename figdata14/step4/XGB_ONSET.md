### STEP 4 — XGBoost alarm timing vs onset (onset-aware)
Source: `figdata14/step4/<cond>/ticks_<tag>.csv` (`alarm_xgb`, `op_t_rel`); onset = 8 s. The summary_<tag>.json detection-latency field floors pre-onset alarms to the onset, so it over-counts; this table uses the true first-alarm time. Raw rows: `figdata14/step4/xgb_alarm_onset.csv`.

| cond | post-onset detections (genuine) | pre-onset false alarms (false at onset) |
|---|---|---|
| A | 1 (A_atk_27 @ 44s) | 4 (A_atk_12 @ 3s, A_atk_23 @ 3s, A_atk_6 @ 5s, A_atk_8 @ 3s) |
| B | 0 (—) | 1 (B_atk_28 @ 4s) |
| C | 0 (—) | 0 (—) |

