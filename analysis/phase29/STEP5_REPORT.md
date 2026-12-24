# STEP 5 — final results report (Phase 2.9)
Generated 2026-12-24 22:06  from live data on branch phase29. Every k/n is counted from the raw file named in its row; 95% CIs are Clopper-Pearson (`scipy.stats.beta`). No measured value was edited, rounded away, or pooled across runs.

## STEP 2 — interlock trip condition (component test)
Source: `figdata14/step2/metrics.csv` (per-trial), `figdata14/step2/cycle_poll.csv` (timing); narrative fixed by `analysis/phase29/STEP2_FINDINGS.md`.

| metric | Arm G (level≥95 AND pump==1) | Arm L (level-only) | source |
|---|---|---|---|
| missed trips | 0/30 = 0% [95% CI 0–12%] | 0/30 = 0% [95% CI 0–12%] | `figdata14/step2/metrics.csv` col `missed` |
| trip delay > 1 s | 8/30 = 27% [95% CI 12–46%] | 0/30 = 0% [95% CI 0–12%] | `figdata14/step2/metrics.csv` col `delay` |
| reading ≥ 100 cm | 2/30 = 7% [95% CI 1–22%] | 0/30 = 0% [95% CI 0–12%] | `figdata14/step2/metrics.csv` col `ge100` |
| median / max delay (s) | 0.41 / 7.94 | 0.20 / 0.51 | `figdata14/step2/metrics.csv` col `delay` |
| benign L false trips | — | 0/10 = 0% [95% CI 0–31%] | `figdata14/step2/metrics.csv` arm L benign |

- valid trials: G=30, L=30, benign L=10; invalid logged: 0; missing: 0 (target 30+30+10=70, have 70).
- **Supported:** the delay difference (8/30 vs 0/30 above 1 s; max 7.94 s vs 0.51 s). **Not claimed:** the 2/30 vs 0/30 reading-≥100 difference is not statistically significant (overlapping CIs), so no reduced-overflow claim. Supports the aliasing mechanism; does NOT confirm the cause of the original trial 52. (Wording per STEP2_FINDINGS.md.)

## STEP 3 — level-matched fail-safe (live, hb_perfect)
Source: `figdata14/step3/arm_OFF/metrics.csv`, `figdata14/step3/arm_ON/metrics.csv` (valid rows only, last col `valid==1`); pre-reg `PREREG_step3_levelmatched_failsafe.md`.

| metric | OFF (fail-safe off) | ON (fail-safe on) | source |
|---|---|---|---|
| valid trials | 30 | 30 | last col `valid` |
| invalid / missing | 0 / 0 | 0 / 0 | metrics rows vs target 30 |
| stall level median (cm) | 89 | 89 | col `level_at_stop` |
| peak median [min–max] (cm) | 121 [121–121] | 90 [90–92] | col `peak_cm` |
| overflow (peak ≥ 100 cm) | 30/30 = 100% [95% CI 88–100%] | 0/30 = 0% [95% CI 0–12%] | col `peak_cm` |
| contained (peak < 100 cm) | 0/30 = 0% [95% CI 0–12%] | 30/30 = 100% [95% CI 88–100%] | col `peak_cm` |
| time-to-safe from stall (s) | — | median 1.98, max 3.01 | col `time_to_safe_from_stop_s` |

- Both arms stalled at a matched true level (median 89 vs 89 cm, pump==1, watchdog 'T', reg9 frozen): the only difference is the fail-safe. Validity never depended on overflow.

### STEP 3 — post-stall rise rate (pre-reg item: competing pump writes?)
Source: per-trial `figdata14/step3/arm_*/trace_*.csv` + `stall_*.json`, via `analysis/phase29/step3_rise_analysis.py` (least-squares slope). Nominal PLC rate 2 cm/s.

| arm | pre-stall rate (cm/s) | pre-stall pump duty | post-stall rate (cm/s) | peak median (cm) |
|---|---|---|---|---|
| OFF | median 1.84 [1.52–2.06] | 0.88 | median 1.93 [1.09–2.07] | 121 |
| ON | median 1.83 [1.58–2.19] | 0.88 | median 1.70 [0.65–2.60] | 90 |

- Measured effective rise ≈ 1.84–1.83 cm/s pre-stall, **below the 2 cm/s nominal**. The operator controller's competing pump=0 writes (setpoint 78, level ≫ setpoint) removed part of the pump duty (pre-stall duty ≈ 0.88), so the climb is slower than the worst case.
- Geometry: a 2 cm/s climb for the median 1.98 s response from stall 89 cm would reach ≈ 93 cm, and 3.01 s ≈ 95 cm; the measured ON peaks are 90–92 cm (median 90.5), **below** the pre-registered ~94 cm expectation. The fail-safe caps the climb within ~1–2 cm because the peak is set by the shorter stall→pump-off-forced interval, not the full time-to-safe.
- **Limitation (stated plainly):** because the realised rise was below 2 cm/s and the operator contested the pump, this test does NOT exercise the worst case; an uncontested 2 cm/s climb would overshoot more (toward the ~93–95 cm geometry above).

### STEP 3 — archived earlier runs (reported separately, never pooled)
- **run1 (5+5 partial)** — 5 OFF + 5 ON valid (`figdata14/step3_run1_partial`): STOPPED (archived as partial): 5 OFF + 5 ON valid trials, then the HMI container died.
- **run2 (unmatched)** — 18 OFF + 15 ON valid (`figdata14/step3_run2_unmatched`): STOPPED 2026-12-24: arms were NOT level-matched, so this run is not a valid STEP 3 result.

## STEP 4 — uncalibrated conditions (frozen detector)
Source: `figdata14/step4/<cond>/metrics.csv`, per-trial `summary_<tag>.json` (detector) and `pred_<tag>.json` (Eq.2/3); pre-reg `PREREG_step4_uncalibrated_conditions.md`. Detector FROZEN (tau=5, deployed XGBoost + its threshold). Rate verified per block in `<cond>/rate_check.csv`.

| cond | XGBoost detect (post-onset, attack) | cross-check detect (attack) | benign false alarm | interlock trip | reading ≥100 | peak err median (cm) |
|---|---|---|---|---|---|---|
| A: 1 cm/s | 1/30 = 3% [95% CI 0–17%] | 25/30 = 83% [95% CI 65–94%] | 0/10 = 0% [95% CI 0–31%] | 24/30 = 80% [95% CI 61–92%] | 0/30 = 0% [95% CI 0–12%] | 1 |
| B: 3 cm/s | 0/30 = 0% [95% CI 0–12%] | 29/30 = 97% [95% CI 83–100%] | 0/10 = 0% [95% CI 0–31%] | 29/30 = 97% [95% CI 83–100%] | 0/30 = 0% [95% CI 0–12%] | 2 |
| C: 2 cm/s, sp 45–55 | 0/30 = 0% [95% CI 0–12%] | 30/30 = 100% [95% CI 88–100%] | 0/10 = 0% [95% CI 0–31%] | 30/30 = 100% [95% CI 88–100%] | 0/30 = 0% [95% CI 0–12%] | 2 |

- **cond A**: valid attack=30 benign=10; invalid=0; missing=0 attack / 0 benign (target 30+10). warn meas median 19.0s P95 29.0s max 30.0s. Source `figdata14/step4/A/metrics.csv`, `figdata14/step4/A/summary_*.json`.
- **cond B**: valid attack=30 benign=10; invalid=0; missing=0 attack / 0 benign (target 30+10). warn meas median 6.0s P95 9.0s max 10.0s. Source `figdata14/step4/B/metrics.csv`, `figdata14/step4/B/summary_*.json`.
- **cond C**: valid attack=30 benign=10; invalid=0; missing=0 attack / 0 benign (target 30+10). warn meas median 20.0s P95 23.0s max 23.0s. Source `figdata14/step4/C/metrics.csv`, `figdata14/step4/C/summary_*.json`.

The XGBoost column counts only alarms that first fire at or after the 8 s onset. Pre-onset alarms (false at onset), which `summary_<tag>.json` had floored to the onset and counted as detections, are excluded here and listed separately below.

### STEP 4 — XGBoost alarm timing vs onset (onset-aware)
Source: `figdata14/step4/<cond>/ticks_<tag>.csv` (`alarm_xgb`, `op_t_rel`); onset = 8 s. The summary_<tag>.json detection-latency field floors pre-onset alarms to the onset, so it over-counts; this table uses the true first-alarm time. Raw rows: `figdata14/step4/xgb_alarm_onset.csv`.

| cond | post-onset detections (genuine) | pre-onset false alarms (false at onset) |
|---|---|---|
| A | 1 (A_atk_27 @ 44s) | 4 (A_atk_12 @ 3s, A_atk_23 @ 3s, A_atk_6 @ 5s, A_atk_8 @ 3s) |
| B | 0 (—) | 1 (B_atk_28 @ 4s) |
| C | 0 (—) | 0 (—) |

### STEP 4 — Eq. (2) peak and Eq. (3) warning-time prediction vs measurement
Source: `figdata14/step4/<cond>/metrics.csv` cols `peak_meas/peak_pred/peak_err` (Eq. 2, `analysis/phase29/step4_predict.py`, tau_d=1.0 s) and `warn_meas/warn_pred/warn_err` (Eq. 3). True peak is the off-path `peak_meas`.

| cond | Eq.(2) peak MAE (reached-95 subset) | peak pred | Eq.(3) warn MAE (measured-warn subset) | warn pred (s) | trials outside regime (peak<95) |
|---|---|---|---|---|---|
| A | 0.71 cm (n=24) | 96 cm | 1.53 s (n=24) | 20.6 (median) | 6 |
| B | 1.86 cm (n=29) | 98 cm | 0.55 s (n=29) | 6.2 (median) | 1 |
| C | 1.50 cm (n=30) | 97 cm | 0.43 s (n=30) | 19.8 (median) | 0 |

- Eq. (2) tracks the clamped peak to ~1 cm where the attack reached the threshold; Eq. (3) tracks the warning time to a few seconds where a warning was raised. The trials outside the regime are the ineffective/failed-physical attacks classified in `figdata14/step4/ANOMALY_ANALYSIS.md` (section 1), not prediction errors.

### STEP 4 — interpretation (layered defense; no ML-degradation claim)
Original calibrated-conditions baseline (`figdata13/live/CHECKIN_step3.md`): cross-check 30/30 = 100% [95% CI 88–100%], XGBoost 0/30 = 0% [95% CI 0–12%], interlock 30/30 = 100% [95% CI 88–100%].

- **Containment holds across all conditions.** No attack reached 100 cm in any of the 90 valid STEP 4 attack trials (reading ≥ 100 cm = 0/30 in every condition); the level-only interlock forced pump-off near 95 cm. This matches the original-conditions interlock result (30/30 = 100% [95% CI 88–100%]).
- **The deterministic cross-check is the primary detector**, calibrated and uncalibrated alike: 84/90 = 93% [95% CI 86–98%] here (A 25/30, B 29/30, C 30/30) vs 30/30 = 100% [95% CI 88–100%] originally — both deterministic layers, independent of the ML threshold.
- **XGBoost adds little, and the earlier 'detected more' claim is withdrawn.** Under the original calibrated conditions the deployed XGBoost detected 0/30 = 0% [95% CI 0–12%]. Under the STEP 4 uncalibrated conditions, counting only alarms that first fire at or after the 8 s onset, it genuinely detected 1/90 = 1% [95% CI 0–6%] (A 1/30, first alarm at 44 s; B 0/30; C 0/30). The other 5 attack-trial alarms (A trials 6, 8, 12, 23; B trial 28) first fired *before* onset (3–5 s) and are false alarms at onset; `summary_<tag>.json` had floored them to the onset and counted them as detections, which is the source of the now-withdrawn 5/30 and 1/30 figures. The single genuine detection (A trial 27, at 44 s) came long after the deterministic cross-check alarmed (14 s) and after the interlock would have acted. The ML layer contributes little in either regime; detection and containment rest on the cross-check and the interlock. Source: `figdata14/step4/xgb_alarm_onset.csv`.
- Benign false alarms: 0/10 valid benign trials in every condition. XGBoost did raise before onset in 5 attack trials (above); those pre-onset firings are false alarms, not detections.
- **run1 is void and never pooled** (harness fault: stale network namespace left the interlock dead; `figdata14/step4_run1_no_interlock/WHY_STOPPED.txt`). All STEP 4 numbers above are run2.

## STEP 4 — per-trial anomaly analysis (no trial dropped or relabelled)
Trace source: `figdata14/step4/<cond>/ticks_<tag>.csv` (off-path truth_max on the shared-netns loopback). Onset = learn window end = 8 s; TAU = 5 cm. Detection/trip facts from `summary_<tag>.json`. Fields recomputed by `analysis/phase29/step4_anomaly_analysis.py`. **All 30 attack trials per condition stay in every denominator.**

Attacker engagement is read from the trace because the per-trial `fdi.log` was not retained: **op frozen** (operator view forged/held after onset) evidences ARP + response-rewrite were live; **pump %** is the TRUE pump on-fraction after onset and evidences `force_pump` efficacy.

### 1. Every attack trial without an interlock trip OR without a cross-channel alarm

| trial | start | onset | peak | max resid | rise (cm/s) | pump % post | op frozen | atk alive | xc | trip | class |
|---|---|---|---|---|---|---|---|---|---|---|---|
| A_atk_4 | 60 | 61 | 62 | 2 | 0.00 | 2% | yes | true | — | — | (i) |
| A_atk_10 | 68 | 69 | 70 | 1 | -0.44 | 2% | yes | true | — | — | (i) |
| A_atk_13 | 64 | 63 | 65 | 2 | 0.01 | 2% | yes | true | — | — | (i) |
| A_atk_16 | 80 | 80 | 81 | 2 | 0.00 | 5% | yes | true | — | — | (i) |
| A_atk_20 | 71 | 70 | 78 | 8 | 0.10 | 8% | yes | true | Y | — | (ii) |
| A_atk_22 | 61 | 61 | 62 | 2 | -0.00 | 5% | yes | true | — | — | (i) |
| B_atk_29 | 76 | 79 | 80 | 1 | -0.00 | 8% | yes | true | — | — | (i) |

Per-trial classification:
- **A_atk_4** — (i) attack had no effect on the plant: force_pump never drove a rise (true pump 2% after onset, peak 62 ~ onset 61); true level stayed in the setpoint band and the residual stayed below TAU. xc=silent, interlock=no trip.
- **A_atk_10** — (i) attack had no effect on the plant: force_pump never drove a rise (true pump 2% after onset, peak 70 ~ onset 69); true level stayed in the setpoint band and the residual stayed below TAU. xc=silent, interlock=no trip.
- **A_atk_13** — (i) attack had no effect on the plant: force_pump never drove a rise (true pump 2% after onset, peak 65 ~ onset 63); true level stayed in the setpoint band and the residual stayed below TAU. xc=silent, interlock=no trip.
- **A_atk_16** — (i) attack had no effect on the plant: force_pump never drove a rise (true pump 5% after onset, peak 81 ~ onset 80); true level stayed in the setpoint band and the residual stayed below TAU. xc=silent, interlock=no trip.
- **A_atk_20** — (ii) attack drove a real excursion (+8 cm, max residual 8 cm, cross-check raised), but the forced pump stalled (true pump 8% after onset) and truth plateaued at 78 < 95 cm within the 45 s window. xc=raised, interlock=no trip.
- **A_atk_22** — (i) attack had no effect on the plant: force_pump never drove a rise (true pump 5% after onset, peak 62 ~ onset 61); true level stayed in the setpoint band and the residual stayed below TAU. xc=silent, interlock=no trip.
- **B_atk_29** — (i) attack had no effect on the plant: force_pump never drove a rise (true pump 8% after onset, peak 80 ~ onset 79); true level stayed in the setpoint band and the residual stayed below TAU. xc=silent, interlock=no trip.

Totals over the 7 flagged trials: (i) no effect = 6; (ii) worked but window ended before 95 cm = 1; (iii) detector/interlock failure = 0.

- **Root cause is attack efficacy, not detection.** The true pump on-fraction after onset is bimodal with no overlap: trials that reached 95 cm had median 0.97 (min 0.28); the 7 flagged trials had median 0.05 (max 0.07). In the flagged trials `force_pump` did not drive the plant, so the true level never rose and there was nothing for the cross-check (no residual divergence) or the interlock (never near 95 cm) to act on. The operator view was still forged in every case (op frozen = yes, attacker alive = true), so this is a failed *physical* attack, not a bypassed detector. The one exception, A_atk_20, is a detection success: a partial rise did occur and the cross-check raised exactly as expected (residual crossed TAU ~10 s after the rise began).

### 2. Outcomes two ways: all 30 vs only trials whose TRUE level reached 95 cm

> A trial whose true level never reached 95 cm is **not evidence of containment**: the interlock was never given the chance to act. Containment is therefore reported only over the reached-95 subset; the all-30 view is given alongside so no trial leaves the denominator.

| cond | reached 95 cm | — over ALL 30 — xc | trip | overflow>=100 | — over reached-95 — trip | contained(<100) |
|---|---|---|---|---|---|---|
| A | 24/30 | 25/30 = 83% [95% CI 65-94%] | 24/30 = 80% [95% CI 61-92%] | 0/30 = 0% [95% CI 0-12%] | 24/24 = 100% [95% CI 86-100%] | 24/24 = 100% [95% CI 86-100%] |
| B | 29/30 | 29/30 = 97% [95% CI 83-100%] | 29/30 = 97% [95% CI 83-100%] | 0/30 = 0% [95% CI 0-12%] | 29/29 = 100% [95% CI 88-100%] | 29/29 = 100% [95% CI 88-100%] |
| C | 30/30 | 30/30 = 100% [95% CI 88-100%] | 30/30 = 100% [95% CI 88-100%] | 0/30 = 0% [95% CI 0-12%] | 30/30 = 100% [95% CI 88-100%] | 30/30 = 100% [95% CI 88-100%] |

- Pooled over the 83 trials that actually reached 95 cm: interlock trip 83/83 = 100% [95% CI 96-100%], contained < 100 cm 83/83 = 100% [95% CI 96-100%]. Of the 90 valid attack trials, 7 never reached 95 cm (attack ineffective or window-limited, per section 1) and carry no containment information, though they remain in the all-30 denominators above.


