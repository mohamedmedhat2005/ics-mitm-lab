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

