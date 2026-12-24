# NUMBER_AUDIT.md — paper (main.tex) vs raw source values

Audit date: 2026-12-23. Scope: every number in the paper's abstract, all nine tables, and the
body text, compared to the VALUE in the raw source file in this repo (not just file existence).
Format: `paper value | source file | source value | verdict`.

RULE (CLAUDE.md / DOCTOR_PLAN.md honesty): no measured result was changed, rounded, or
reinterpreted here. Where the paper and a raw value differ, it is reported as MISMATCH and the
push is held.

The paper (main.tex) lives OUTSIDE the repo and is never committed; only the repo's raw data is
pushed. The one discrepancy below is a paper-vs-source rounding question, not a wrong value in
any file being pushed.

================================================================================
## RESULT (after correction): all numbers match the raw source under ROUND_HALF_UP.

Code-based rounding check (analysis/phase29/round_check.py, Decimal ROUND_HALF_UP to the number of
decimals printed in the paper, raw values read from the source files): 84 checks, ALL PASS.

Two rounding errors were found and the paper (main.tex, outside the repo) was corrected:
- multi_reg LORO AUC median: raw 0.784758 -> half-up 2dp = 0.78. Paper said 0.79. FIXED -> 0.78.
- multi_reg LORO AUC worst (min): raw 0.314951 -> half-up 2dp = 0.31. Paper said 0.32
  (double-rounded 0.31495 -> 0.315 -> 0.32). FIXED -> 0.31.
  SOURCE both: figdata14/loro_variance/loro_variance_results.json by_attack_profile[multi_reg]
  (median, min) and worst5[0] (recording attack_multi_reg_6, auc 0.31495098).
No other row fails half-up.

Two values that look like mismatches but are CONSISTENT (documented, not errors):
- Table VI / fullstack hb_perfect peak max = 121 cm vs the 120 cm clamp.
  121 = redundant sensor reg6 = true_level + noise in {-1,0,0,+1}; at the 120 clamp a +1 draw
  gives 121. Primary operator level reg0 = true_level - bias (bias=0) has max 120.
  peak_cm = max(reg0, reg6) by the logger's definition. CONSISTENT with the clamp.
  Primary-level (reg0) maximum = 120 cm.
- Table IX: cross-ch "297/300" and interlock "298/300" are two different metrics, both correct:
  cross-channel ALARM fired 100+98+99 = 297/300; interlock CONTAINMENT (no overflow>=100) =
  300 - 2 overflow = 298/300 (the 2 overflows are both hb_perfect). watchdog_trip count is 297.

================================================================================
## ABSTRACT  (all MATCH)
- 13.6 s overflow after rise | figdata11/tank_recompute/tank_metrics.txt | 22.123-8.546=13.577 -> 13.6 | MATCH
- XGBoost LORO 0.85+-0.18 | figdata12/models2/results2.json full/XGBoost/loro_cv | 0.852+-0.183 | MATCH
- recall 0.54 | results2.json XGBoost fp5 K1 attack recall | 0.5424 | MATCH
- 300 adaptive trials | 3 profiles x n=100 | 300 | MATCH
- interlock contains 298 | sum overflow100 = 2 -> 300-2 | 298/300 | MATCH
- fail-safe 30/30 | figdata14/stall_inject/stall_summary.json arm B | 30/30 self-trip | MATCH
- cross-channel flags 297 offline | 100+98+99 xchan_alarm_K1 | 297/300 | MATCH
- 30/30 real time | figdata13/live/live_results.log | 30/30 | MATCH
- 7 s before trip | figdata13/sensitivity live tau5_K1 warn | median 7.0 | MATCH

================================================================================
## TABLE II (Experimental Configuration)  (MATCH; config sizes)
- 153 recordings (109 train + 44 held-out) | figdata12/dataset_stats.txt | 109 + 44 = 153 | MATCH
- 3 x 100, 2 x 30 campaigns, 45-trial live, 4.98 h soak | figdata14/n100_*, stall_inject (30),
  figdata13/live (45), figdata13/soak/soak_results.log (4.98 h) | MATCH

================================================================================
## TABLE III (Individual Defense Results)  (all MATCH)
- Data-liveness 30/30 static | paper_numbers.md sec.3 / figdata11/failopen_n30 | 30/30 | MATCH
- 0/30 adaptive | same | 0/30 (EVADED, the motivating gap) | MATCH
- 0/3591 benign polls | figdata3c/b6_soak.txt | "total polls: 3591 false_alarms: 0" | MATCH
- latency 4.029 s | figdata11/liveness_latency/latency_precise.csv | 4.029 | MATCH
- Interlock 30/30 contained | figdata11/p24_interlock + p24b_failsafe | 30/30 | MATCH
- 0/340 benign polls | denominator 340 from figdata11/interlock/soak_meta.txt ("polls 340");
  numerator 0 trips from figdata11/interlock/soak_watchdog.log (0 TRIP/FAILSAFE lines logged over
  the soak) | 0/340, CP 95% CI [0.000, 0.011] (scipy beta.ppf) | MATCH
- latency 0.273 s | figdata11/interlock_v2/latency_v2.csv | n=29 mean 0.2731 (sd 0.152) | MATCH
- Anti-ARP 30/30 | figdata11/antiarp/attack_latency.csv | 30/30 | MATCH
- 0/40 benign | figdata11/antiarp/benign.csv | 0/40 | MATCH
- latency 1.779 s | figdata11/antiarp/attack_latency.csv | 1.779 | MATCH
- DPI 60/60 reached | figdata11/dpi_soak/dpi_soak.csv | 60/60 | MATCH

================================================================================
## TABLE IV (Defense Hardening before -> after)  (all MATCH)
- Direct PLC write: reachable -> blocked 30/30; overflow 0/30 | paper_numbers.md sec.6 | 0/30
  overflow, 30/30 blocked, mean peak 76.9 | MATCH
- DPI value gap FC16/23: out-of-range 30/30 -> 0/30 | paper_numbers.md sec.6 | MATCH
- mTLS wrong CN: reached 10/10 -> 0/10 (checkHost) | paper_numbers.md sec.7 | 10/10 -> 0/10 | MATCH
- Interlock loss of signal: overflow 10/10 -> trip 10/10; overflow 0/10 | paper_numbers.md sec.5
  (linkloss/kill 0/10 before; after 10/10 trip, 0/10 overflow) | MATCH
- Liveness fail-open: 0/30 alarms -> 30/30 | paper_numbers.md sec.3 | MATCH
- IP takeover internal legs: 6/10 and 10/10 -> 0/10 | paper_numbers.md sec.8 | MATCH
- RQ1 text: port rule 0/30 mean peak 76.9 | figdata11/p25.../paper_numbers sec.6 | MATCH
- positive control HMI cert reaches PLC 10/10 | paper_numbers.md sec.7 | 10/10 | MATCH

## INTERLOCK TRIP LEVEL (RQ1 hardening narrative)  (MATCH; wording corrected)
- "The interlock trips at 95.6 +/- 0.5 cm" | figdata2/results_fdi.csv column trip_level
  | n=30, mean 95.60, sample SD 0.498 (min 95, max 96) | MATCH.
  NOTE: trip_level is the level at which the interlock tripped, NOT a peak/cap. The paper
  previously said "caps the true level at 95.6+/-0.5"; corrected to "trips at 95.6+/-0.5 cm".

## INTEGRATED CAMPAIGN  (all MATCH)
- static 30/30 liveness + interlock; adaptive 0/30 liveness, 30/30 interlock; mean peak 95.7;
  no-interlock control 30/30 | figdata11/p25b_defended/run.out L128-131 | liveness 0/30 & 30/30,
  interlock 30/30, overflow120 0/30, mean_peak 95.7/95.8 | MATCH

================================================================================
## TABLE V (Learned Detection @5% FP)  (all MATCH)
Source: figdata12/models2/results2.json (full/models/*).
- XGBoost: LORO 0.85+-0.18 (0.852+-0.179) | AUC 0.942 | recall 0.542 | prec 0.870 | FP 0.044 | MATCH
- RF:      LORO 0.79+-0.20 (0.792+-0.199) | AUC 0.950 | recall 0.647 | prec 0.871 | FP 0.052 | MATCH
- LR:      LORO 0.48+-0.36 (0.483+-0.364) | AUC 0.898 | recall 0.552 | prec 0.749 | FP 0.101 | MATCH

## RQ2 TEXT  (one MISMATCH, rest MATCH)
- LORO 0.852+-0.179 / 0.792+-0.199 / 0.483+-0.364 | results2.json | MATCH
- median XGB AUC noise_match 0.99 | loro_variance by_attack_profile | 0.9944 | MATCH
- median XGB AUC low_slow 0.99 | same | 0.9941 | MATCH
- multi_reg median 0.78 (corrected from 0.79) | same | 0.784758 -> 0.78 | MATCH
- multi_reg SD 0.27 | same (std) | 0.267621 -> 0.27 | MATCH
- multi_reg WORST 0.31 (corrected from 0.32) | same (min) | 0.314951 -> 0.31 | MATCH
- 5% FP recall 0.54-0.65 | results2.json | 0.542 (XGB) .. 0.647 (RF) | MATCH
- confusion 1017/152/858/3286 | results2.json XGBoost fp5 K1 | TP 1017 FP 152 FN 858 TN 3286 | MATCH
- PR-AUC XGB 0.870 / RF 0.886 | figdata13/extras/ml_extras.log | 0.8696 / 0.8864 | MATCH
- RF recall hb_perfect 0.357 / poll_sync 0.558 | paper_numbers.md sec.9c | 0.357 / 0.558 | MATCH
- debounce K=2 FP 0.036, recall 0.497, 21 s max latency | results2.json / paper_numbers sec.9d | MATCH
- no-hb LR "1% FP" -> 36.2% held-out FP | paper_numbers.md sec.9e | 36.2% | MATCH
- XGBoost 0.345 ms/row | paper_numbers.md sec.9f | 0.345 ms | MATCH
- deep LORO CNN 0.68+-0.11, GRU 0.53+-0.12, LSTM 0.57+-0.14 (3 seeds mean+-popSD)
  | figdata13/deep/{cnn,gru,lstm}{,_seed1,_seed7}_results.json loro_cv/auc_mean
  | CNN mean(0.7135,0.5399,0.7998)=0.684 popSD 0.108; GRU mean(0.4156,0.4792,0.6934)=0.529 popSD
    0.119; LSTM mean(0.6390,0.3729,0.6971)=0.570 popSD 0.141 | MATCH
- deep 5%-FP recall 0.39-0.46 | deep per-seed fp5 attack recall means | CNN 0.401 GRU 0.459 LSTM
  0.392 | MATCH

================================================================================
## SEC. WHITE-BOX EVASION / ADVERSARIAL TRAINING  (all MATCH)
Source: figdata12/adv/adv_results.json.
- XGB recall 0.542 -> 0.000 [0,0.002] | deployed clean 0.5424 -> evasion 0.0 (ci 0,0.00614) | MATCH
- median two perturbed features | knobs_to_evade_median | 2.0 | MATCH
- adv-training evasion recall 0.334 [0.313,0.356] | adv_trained evasion | 0.3339 [0.3125,0.3557] | MATCH
- clean 0.542 -> 0.485 | adv_trained clean | 0.4853 | MATCH
- FP 0.043 | adv_trained heldout_fp | 0.0433 | MATCH
- sequence retained CNN 3.5% / LSTM 15% / GRU 38% (mean over 3 seeds of
  evasion/attack_recall_among_baseline_detected) | figdata13/deep/* | CNN mean(0,0.105,0)=0.035;
  LSTM mean(0,0.4575,0)=0.1525; GRU mean(0.646,0.31,0.175)=0.377 | MATCH

================================================================================
## TABLE VI (Adaptive Campaigns n=100)  (all MATCH)
Sources: figdata13/n100 (multi_reg), figdata14/n100_hb_perfect, figdata14/n100_poll_sync,
each */fullstack_results.json + */indep/indep_results.json.
- Learned-detector alarm 0/0/0 | sum ml_alarm_K1 | 0/0/0 | MATCH
- Liveness alarm 0/0/0 | sum liveness_alarm | 0/0/0 | MATCH
- Cross-channel alarm 100/98/99 | sum xchan_alarm_K1 | 100/98/99 | MATCH
- Interlock trip 100/98/99 | sum watchdog_trip | 100/98/99 | MATCH
- Overflow>=100 0/2/0 | sum overflow100 | 0/2/0 | MATCH
- Peak mean/max 95.5/97, 95.9/121, 95.3/98 | metrics.csv peak_cm | 95.5/97, 95.9/121, 95.3/98 | MATCH
  (121 explained at top: redundant sensor reg6 at clamp; primary reg0 max 120)
- CP CIs 100/100 [0.964,1]; 99/100 [0.946,1]; 98/100 [0.930,0.998]; 2/100 [0.002,0.070];
  0/100 [0,0.036] | Clopper-Pearson of the above counts | MATCH
- median trip time 19.1-19.2 s | fullstack trip_time_s median | multi_reg 19.07, hb_perfect 19.18,
  poll_sync 19.10 | MATCH
- trial 52 overflow / cross-ch flagged 24 s after onset | figdata14/n100_hb_perfect trial 52 |
  peak 121, trip NA; cross-channel flagged | MATCH
- fail-safe arms: without 30/30 overflow; with 30/30 self-trip median 2.3 (max 3.0)
  | figdata14/stall_inject/stall_summary.json | arm A 30/30 overflow, arm B 0/30 overflow,
  30/30 self-trip, median 2.34, max 3.0 | MATCH

================================================================================
## SEC. RQ3 (Independent-Channel Detection)  (all MATCH)
- multi_reg flagged median 4 s (P95 5, max 6) | figdata13/n100/indep xchan_lat_K1 | 4/5/6 | MATCH
- early warning median 6.8 s (range 3.2-13.4) | figdata13/sensitivity task_a_n100 tau5_K1
  lead_time | median 6.834, min 3.194, max 13.360 | MATCH
- benign 800 pre-attack samples mean rho 0.35, |rho|<=2 | paper_numbers.md sec.13 | 0.35, max 2 | MATCH
- McNemar p<10^-6 | figdata13/extras/ml_extras.log | b=0 c=23, p=2.384e-7 | MATCH
- 3 unflagged = carry-over trial 53 + 2 never-unsafe | narrative, consistent with 297/300 | MATCH
- overshoot to evade: median 21.5, max 31 | figdata13/n100/indep evade_forced_show_overshoot
  | median 21.50, max 31.0 | MATCH
- stealthy-evasion earlier 30-trial 0/30 | paper_numbers.md sec.13 | 0/30 | MATCH
- single-channel overfill 54/100 | figdata13/n100/indep overfill_alarm_K1 | 54/100 | MATCH
- live 30/30 (median 3.0, P95 5.0, worst 30) | figdata13/sensitivity task_a_live tau5_K1 +
  figdata13/live/live_results.log | detection 30/30, latency median 3.0 P95 5.0 max 30.0 | MATCH
- live learned 0/30; interlock 30/30 | figdata13/live/live_results.log | 0/30, 30/30 | MATCH
- early warning live 4-9 s median 7 | figdata13/sensitivity live tau5_K1 warn 7.0 [4.0] | MATCH
- eq.(warn) MAE 1.1 s | figdata14/atk30_diagnosis/atk30_diagnosis_results.json t_warn_check
  mae_apriori_s | 1.1444 -> 1.1 | MATCH
- read skew 0.32 s | figdata13/live/live_results.log | mean 0.322 | MATCH
- model baseline operator 0/100, off-path 0/100 (benign FP 1/100) | figdata14/model_baseline
  model_i_operator_only 0/100, model_ii_offpath 0/100 (benign FP 1/100) | MATCH

================================================================================
## TABLE VII (Emulated Compromise of Off-Path Read n=100)  (all MATCH)
Sources: figdata14/compromised_channel/compromised_channel_results.json (bias/delay/freeze),
         figdata14/g1_g2_followup/g1_g2.log (drift), figdata14/g3_followup/g3_results.json (latch).
- Cross-ch alarm (cross_channel/detection/rate): bias/delay 100/100, freeze 0/100 | MATCH
- Benign FP: bias-5 0, bias+5 94, delay2 0, delay4 9, freeze 0 (/100) | MATCH
- Interlock overflow100: bias-5 100, bias+5 0, delay2 31, delay4 99, drift 100/100, freeze 100 | MATCH
- + alarm-latch overflow100 (g3 part2 K1): all 0 except drift_0.5 18/100 and freeze 100/100 | MATCH
- drift rows cross-ch 100/100 both; interlock overflow 100/100 both | g1_g2.log | MATCH
- footnote: no false trip over 145 benign windows | figdata14/stuck_sensor pooled_fp 0/145 | MATCH

## TABLE VIII (Cross-Channel Threshold Sensitivity)  (all MATCH)
Source: figdata13/sensitivity/sensitivity_results.json (task_a_n100 + task_a_live_45trial).
- tau2 K1: warn 8.6 [4.4], 100/100, live FP 2/15, live warn 8.0 [5.0] | 8.628[4.356],100,2/15,8.0[5.0] | MATCH
- tau2 K2: 7.6 [3.4], 100/100, 0/15, 7.0 [4.0] | 7.628[3.356],100,0/15,7.0[4.0] | MATCH
- tau5 K1: 6.8 [3.2], 100/100, 0/15, 7.0 [4.0] | 6.834[3.194],100,0/15,7.0[4.0] | MATCH
- tau10 K1: 4.7 [0.2], 100/100, 0/15, 4.0 [1.0] | 4.672[0.191],100,0/15,4.0[1.0] | MATCH
- tau10 K2: 3.7 [-0.8], 98/100, 0/15, 3.0 [0.0] | 3.672[-0.806],98,0/15,3.0[0.0] | MATCH
- detection 100/100 offline, 30/30 live; offline benign FP 0/100 every row | MATCH
- skew robustness benign FP 0/100 for skew 0.5/1/2 s | figdata13/sensitivity/sensitivity_results.log TASK B | MATCH
- stuck-sensor rule: freeze 100/100, median peak 82 cm, drift 0/100
  | figdata14/stuck_sensor (N=3 freeze 100/100, virtual_peak_median 82.0) + g1_g2.log
    (stuck_check on drift 0/100) | MATCH

================================================================================
## TABLE IX (MITRE ATT&CK mapping)  (all MATCH; see 297 vs 298 note at top)
- anti-ARP 30/30 | figdata11/antiarp | 30/30 | MATCH
- cross-ch 297/300 | sum xchan_alarm_K1 100+98+99 | 297 | MATCH
- liveness 30/30 | figdata11/failopen_n30 | 30/30 | MATCH
- interlock 298/300 (containment) | 300 - 2 overflow100 | 298 | MATCH

================================================================================
## DISCUSSION / LIMITATIONS  (all MATCH)
- soak 4.98 h, 17,319 benign samples, 0 false alarm, CPU mean <=3% peak 4%, 0.20 s restart
  | figdata13/soak/soak_results.log | 4.98 h, 17319 rows, 0 FP (liveness/wd/XGB/cross), plc CPU
    mean 3.0 max 4.0, restart 0.199 s | MATCH
- read latency 0.44/0.66/1.00/1.58 ms; 2087/1255/949/718 reads/s
  | paper_numbers.md sec.8 (figdata11/p28_chain latency) | p50 0.438/0.660/1.001/1.580;
    throughput 2087/1255/949/718 | MATCH
- |rho| max 2 cm offline, 3 cm live | paper_numbers.md sec.13 | 2 offline, 3 live | MATCH
- heartbeat verifier emulation: 30/30 forged, 30/30 older replayed; latest-repeat caught by 4 s
  stall rule | figdata14/hb_mac_verifier/hb_mac_verifier_test.log | forged 30/30,
  replay_outside_window 30/30, replay_inside_window_substitute 0/30 (stall rule) | MATCH
- heartbeat verifier loopback: 30/30 forgeries, 1 false alarm in 30 benign
  | figdata14/hb_mac_verifier/hb_mac_live_test_results.json | forged_no_key_live 30/30,
    benign_netem_live 1/30 | MATCH

================================================================================
## TANK MODEL / BASELINE (Sec. II / III)  (all MATCH)
Source: figdata11/tank_recompute/tank_metrics.txt.
- rise start 8.5 s | 8.546 | MATCH
- cross 100 cm 22.1 s | 22.123 | MATCH
- clamp 120 cm 32.2 s | 32.17 | MATCH
- spill 95.5 cm.s | spill_proxy_trapezoid 95.48 | MATCH
- HMI frozen at 72 cm | hmi_level_while_alarmed [72] | MATCH

================================================================================
## COMPLETENESS PASS — result numbers in main.tex not rowed above (all MATCH)
Extracted every numeric token from the body of main.tex (begin{document}..thebibliography) with
a script; 216 distinct tokens, 44 not textually present in this audit. Of those 44, the result-
bearing 8 are rowed here; the remaining 36 are non-results: author emails (2005, 177), standard
numbers (NIST 800-82, IEC 62443), software versions (Python 3, pymodbus 3.6.9, scapy 2.8.0,
stunnel 5.72, Docker 28.5.2), IPs/ports (172.20/172.18/127.0, 502/1502/5443/5020), LaTeX table
specs (tabcolsep 2.5, column widths 1.75/2.9/2.05/1.05/2.35/1.9), and MITRE ATT&CK IDs
(T0880/T0879/T0832/T0830/T0814/T0831/T0836, M0812/M0810/M0802/M0814/M0937/M0807/M0813/M0815,
T1692.001/.002) -- identifiers, not measurements.

- multi_reg peak MAX 97.0 cm | figdata13/n100/metrics.csv peak_cm max | 97.0 | MATCH
- 12,617 training samples | figdata12/dataset_stats.txt "=== train : 109 recordings, 12617 rows ===" | 12617 | MATCH
- 675 ticks over 15 non-attack live trials | figdata13/live/ticks_{ben,imp}_*.csv | 15 files x 45
  data rows (excl. header) = 675 | MATCH
- 669-packet attack capture | figdata2/attack_evidence.pcap (packet count) = figdata2/eve.json
  decoder pkts | 669 | MATCH
- CP lower bound 0.884 for a 30/30 proportion | scipy beta.ppf(0.025,30,1) | 0.8843 | MATCH
- interlock trips at 95.6+/-0.5 cm | figdata2/results_fdi.csv trip_level | n=30 mean 95.60 sample
  SD 0.498 | MATCH (see INTERLOCK TRIP LEVEL section; trip level, not a cap)
- liveness static-replay detection 4.03 s | figdata11/liveness_latency/latency_precise.csv |
  mean 4.02891 -> 4.03 (same datum as the 4.029 table value, 2 dp here) | MATCH
- Table VI footnote CP CIs: 100/100 [0.964,1], 99/100 [...,1.000] | scipy beta.ppf |
  lower 100/100 = 0.9638 -> 0.964 ; upper 99/100 = 0.9997 -> 1.000 | MATCH
- Trial 53 started at 116 cm | figdata14/n100_hb_perfect/ground_53.csv first row level | 116 | MATCH

================================================================================
## STEP 3 — three differences explained from the raw files (no guessing)

3a) XGBoost LORO "0.852 +/- 0.179": SOURCE = figdata12/models2/results2.json
    full/models/XGBoost/loro_cv = {auc_mean 0.8519392, auc_sd 0.1785245, auc_n 50}
    (0.8519392 -> 0.852 ; 0.1785245 -> 0.179). Same deployed run (seed 42), same 50 both-class
    recordings (auc_n=50).
    loro_variance/fair_loro_compare report 0.183 because the ORIGINAL eval (eval_light2) saved
    only summary stats, never the per-fold AUCs (loro_variance.py lines 7-8). The variance study
    therefore RE-COMPUTED the 50 per-recording AUCs independently via
    fair_loro_compare.xgb_loro_matched (loro_variance.py line 60 reads fair_loro_compare.json,
    line 64 recomputes). That recompute yields mean 0.8518143, pop-SD 0.1834077 -> 0.183.
    The two per-recording AUC arrays differ slightly (means 0.85194 vs 0.85181), so the SDs
    differ (0.179 vs 0.183). The paper's headline uses results2.json (0.179). The per-profile
    median/SD/worst can only come from the recompute (the only source with per-recording AUCs);
    both round to the same 3dp mean (0.852), so the paper is internally consistent.

3b) Interlock latency n=29 vs 30 trials: figdata11/interlock_v2/latency_v2.csv has all 30 rows.
    Trial 13 has peak_true_cm=86, reached_100=0, tripped=0, latency_s=NA -- the level peaked at
    86 cm, never reached the 95 cm trip condition, so the interlock never needed to trip and no
    detect->command latency exists to measure. 29/30 trials tripped; the mean 0.273 s is over
    those 29. Not a lost trial -- a trial with nothing to time.

3c) Interlock latency SD: pop-SD (ddof=0) over the 29 = 0.1516; sample-SD (ddof=1) = 0.1543.
    The PAPER (main.tex, Table III) prints only the latency 0.273 s and NO SD, so neither 0.152
    nor 0.154 is a paper number. REPORT_AR.md (internal Arabic report, not the paper) prints
    "0.273 +/- 0.154", i.e. the sample SD (0.1543 -> 0.154). Immaterial to the paper audit.

---

## SUPPLEMENT (release tag `ipcs2027`) — paper-number verification, 2026-12-24

Every number the paper's supplement (`docs/supplement/supplement.pdf`) states was recomputed
from the raw files below, in this session, and matched. Tolerances: counts exact; times to the
decimal places the supplement prints. All 24 checks PASSED; none required a correction.

### S2 — Matched channel-vs-detector comparison (timely detections of 300)
Source: `figdata14/matched_channel/results_v2.json` (generator `matched_channel_comparison.py`,
xgboost 3.5.0 / scikit-learn 1.10.0). Per-config provenance in `figdata14/matched_channel/README.md`.
- LR operator -> operator+x_r = **102 -> 204** | MATCH
- XGBoost seed 42 operator -> operator+x_r = **200 -> 224** | MATCH
- XGBoost operator+x_r over seeds {42,1,7} = {224,224,222} = **222 to 224** | MATCH
- rule x_r - x_o > 5 cm, timely = **297** | MATCH

### S1 — Adaptive campaigns, recorded trip times
Source: same run, `rule.*.trip_time_available` (trip = ground `g_safety==1` after onset, over
the three profiles figdata13/n100 + figdata14/n100_hb_perfect + figdata14/n100_poll_sync).
- recorded trip times = **296** of 300 | MATCH

### S5 — Interlock trip condition (component test, n=30 per arm)
Source: `figdata14/step2/metrics.csv`. arm G = "level and pump on" (pump guard); arm L = "level only".
- delay > 1 s: G **8/30**, L **0/30** | MATCH
- max crossing-to-trip delay: G **7.943 s -> 7.9**, L **0.512 s** | MATCH
- reading >= 100 cm: G **2/30**, L **0/30** | MATCH
- Fisher exact (scipy), delays contingency [[8,22],[0,30]] = **p 0.00458**;
  peaks contingency [[2,28],[0,30]] = **p 0.492** | MATCH

### S6 — Level-matched interlock stall injection (n=30 per arm)
Source: `figdata14/step3/arm_OFF/metrics.csv`, `figdata14/step3/arm_ON/metrics.csv`.
- median stall (`level_at_stop`): OFF **89 cm**, ON **89 cm** | MATCH
- peak >= 100 cm (overflow): OFF **30/30**, ON **0/30** | MATCH
- time from stall to safe (ON, `time_to_safe_from_stop_s`): median **1.979 -> 1.98 s**,
  max **3.006 -> 3.01 s** | MATCH
- peak range with fail-safe on (`peak_cm`): **90 to 92 cm** | MATCH

### S7 — New operating conditions (frozen detector; 30 attack + 10 benign per condition)
Source: `figdata14/step4/<A,B,C>/metrics.csv`, `summary_<tag>.json`, `ticks_<tag>.csv`;
XGBoost onset split from `analysis/phase29/step4_xgb_onset.py` -> `figdata14/step4/xgb_alarm_onset.csv`.
- cross-channel alarm = **84/90** (A 25, B 29, C 30) | MATCH
- reached 95 cm = **83/90** (A 24, B 29, C 30) | MATCH
- tripped of those that reached 95 cm = **83/83** | MATCH
- reading >= 100 cm = **0/90** | MATCH
- XGBoost alarms in attack trials = **6/90**, of which **5** first fire before the 8 s onset
  (A trials 6, 8, 12, 23; B trial 28); the 6th (A trial 27) at 44 s | MATCH
- warning-time MAE (mean |warn_err| over measured-warn trials): A **1.53 s**, B **0.55 s**,
  C **0.43 s** | MATCH

### S3 — Missed trip in hb_perfect trial 52 (poll/pump aliasing replay)
Source: `analysis/phase29/trial52_alias_replay.py` run from the repo root on the recorded trace
`figdata14/n100_hb_perfect/ground_52.csv` (poll periods from `figdata14/stall_inject/arm_{A,B}/trace_*.csv`);
saved output `figdata14/trial52_replay.json`.
- missed phases at the median poll period 0.5029 s = **0.272 = 272 of 1000** | MATCH
  (supporting: pump-on fraction at >=95 cm 0.511; pump cycle 0.503 s; level-only misses 0)
