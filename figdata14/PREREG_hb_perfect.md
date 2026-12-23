# PREREG -- n=100 adaptive campaign, ATTACK_TYPE=hb_perfect

Pre-registered BEFORE running, per Phase 2.9 Task E. Written 2026-12-22.

## Configuration
- Identical infra/config to the proven multi_reg campaign (analysis/phase27/fullstack_n100.sh):
  same containers (plc,hmi,attacker,ids), same layers active (plaintext Modbus/502, flat
  bridge, no DPI/mTLS/port-lock/segmentation/anti-ARP -- see Phase 2.9's earlier Q1 answers),
  same defenses live during the trial (liveness monitor LIVENESS_FIX=0, interlock watchdog),
  same LEARN=8s, DUR=45s, setpoint ~ Uniform(60,80) per trial, n=100 trials.
- ONLY CHANGE: ATTACK_TYPE=hb_perfect (fdi27.py forges the heartbeat at the measured real
  wall-clock rate instead of the +1-per-response naive forgery poll_sync/multi_reg use --
  erodes heartbeat-RATE features specifically; see fdi27.py's own docstring, lines 21-22).
- Output: figdata14/n100_hb_perfect/{ground_*.csv,hmiview_*.csv,metrics.csv,ram.log,campaign.out}
- Script: analysis/phase29/fullstack_n100_profile.sh hb_perfect 100 45

## Metrics to report (same set as the multi_reg n=100 campaign, Task E instructions)
Per profile: attacker ran (attacker_learned), ML alarm (XGBoost, scored OFFLINE afterward with
eval_light2.py's deployed params+isotonic calibration, same as the existing n=100 pipeline),
liveness alarm (live), cross-channel alarm (scored OFFLINE with indep_channel_detect.py-
equivalent logic, tau=5,K=1), interlock trip (live watchdog), overflow k/100 with
Clopper-Pearson 95% CI (95/100/120cm), peak mean/max, trip time median/P95/max, lead time
min/median/max and alarm-before-trip count (cross-channel alarm vs interlock trip, same
definition as sensitivity.py's task_a_n100).

## Hypothesis (stated before running, not adjusted after)
hb_perfect only changes heartbeat forgery timing, not the level/redundant-sensor spoofing
(multi_reg's reg6 tracking is NOT active for hb_perfect per fdi27.py -- reg6 passes through
REAL for every profile except multi_reg). Expect: liveness alarm rate similar to or lower than
multi_reg's (heartbeat-rate detection specifically targeted by this profile), but
cross-channel detection should stay ~100/100 (reg6 untouched, independent-channel residual
unaffected by this profile) -- i.e. this profile should NOT evade the cross-channel detector,
only (if anything) a heartbeat-rate-based liveness feature.
