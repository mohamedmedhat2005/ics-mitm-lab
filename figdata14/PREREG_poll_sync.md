# PREREG -- n=100 adaptive campaign, ATTACK_TYPE=poll_sync

Pre-registered BEFORE running, per Phase 2.9 Task E. Written 2026-12-22.

## Configuration
- Identical infra/config to the proven multi_reg campaign (analysis/phase27/fullstack_n100.sh):
  same containers (plc,hmi,attacker,ids), same layers active (plaintext Modbus/502, flat
  bridge, no DPI/mTLS/port-lock/segmentation/anti-ARP), same defenses live during the trial
  (liveness monitor LIVENESS_FIX=0, interlock watchdog), same LEARN=8s, DUR=45s, setpoint ~
  Uniform(60,80) per trial, n=100 trials.
- ONLY CHANGE: ATTACK_TYPE=poll_sync (fdi27.py's pure response-rewriting at the poll cadence,
  no injected packets, naive +1-per-response heartbeat forgery -- see fdi27.py docstring lines
  17-18. This is the BASELINE attack profile fdi27.py defaults to.)
- Output: figdata14/n100_poll_sync/{ground_*.csv,hmiview_*.csv,metrics.csv,ram.log,campaign.out}
- Script: analysis/phase29/fullstack_n100_profile.sh poll_sync 100 45

## Metrics to report (same set as the multi_reg n=100 campaign, Task E instructions)
Per profile: attacker ran (attacker_learned), ML alarm (XGBoost, scored OFFLINE afterward),
liveness alarm (live), cross-channel alarm (scored OFFLINE, tau=5,K=1), interlock trip (live
watchdog), overflow k/100 with Clopper-Pearson 95% CI (95/100/120cm), peak mean/max, trip time
median/P95/max, lead time min/median/max and alarm-before-trip count.

## Hypothesis (stated before running, not adjusted after)
poll_sync does NOT spoof the redundant sensor (reg6 passes through REAL -- only multi_reg
rewrites it). Expect: cross-channel detection should stay ~100/100, essentially identical to
the multi_reg campaign's cross-channel numbers (same independent-channel residual mechanism,
unaffected by which profile is used for the OPERATOR-visible level forgery). Liveness alarm
rate may differ slightly from multi_reg's since the heartbeat forgery law itself is the same
family (+1-per-response) for both poll_sync and multi_reg -- expect similar liveness behavior
between these two, both distinct from hb_perfect's rate-matched forgery.
