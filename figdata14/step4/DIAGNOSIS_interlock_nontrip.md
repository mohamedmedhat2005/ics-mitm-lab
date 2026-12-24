# STEP 4 run1 — interlock-never-tripped diagnosis (read-only)

Date: 2026-12-24. The first STEP 4 run (gate PID 1137951) was STOPPED because the interlock
(level-95 backstop) never tripped in ANY attack trial. The run is resumable (do_one skips completed
`pred_<tag>.json`), so stopping discarded no data.

**Count reconciliation (fixes the 47-vs-50 inconsistency):** this diagnosis was written from a
mid-stop snapshot of **47** finished attack trials (A=20, B=17, C=10). The final archived run1 holds
**50** attack trials (A=20, B=20, C=10) — the three remaining B trials flushed before the stop
completed. The on-disk archive count is authoritative; the conclusion is identical for both counts
(0 interlock trips, every attack trial reached ≥100 cm). See
`figdata14/step4_run1_no_interlock/WHY_STOPPED.txt` (50 attack + 15 benign + 6 smoke rows). The
per-condition lines below are the 47-trial snapshot (B shown as 17/17) and are preserved as written.

## What the saved traces show (source: `figdata14/step4/<cond>/ground_<tag>.csv`, `summary_<tag>.json`)
Per-trial table + per-condition summary: `analysis/phase29/step4_interlock_diag.py`,
`figdata14/step4/diag/interlock_diag.csv`.
- A (1 cm/s): 20/20 reached ≥100 cm, trips 0/20, pump on-fraction above 95 = 1.00.
- B (3 cm/s): 17/17 reached 121 cm, trips 0/17, pump on-fraction above 95 = 1.00.
- C (2 cm/s): 10/10 reached 121 cm, trips 0/10, pump on-fraction above 95 = 1.00.
- Safety register never set (0 overwrites 1→0 seen); crossing→trip delay undefined (no trip).

## Interlock logic (STEP 4 interlock = `defense/watchdog.py`)
`safe_level = max(primary reg0, redundant reg6); if safe_level >= 95 and pump == 1: trip`.
SAFETY_LIMIT = TANK_MAX_CM - 5 = 95.

## Rules out hypothesis (b)
(b) was "interlock saw pump=0 above 95 because of competing pump writes". The TRUE pump
(ground trace, read on PLC loopback) was ON for 100% of samples above 95 cm in every trial, for
tens of seconds (n_above 55–348 samples). There were no competing pump writes winning at the
true level. So (b) is rejected.

## The unresolved sub-cause (why the run was stopped per "if unclear, stop and tell")
The multi_reg MITM demonstrably spoofs the operator/network view: for A_atk_1 the true level was
117 cm / pump 1, while the HMI feed (`hmiview_A_atk_1.csv`) showed level 76 / pump 0 / redundant 77.
The cross-check detector fired in 49/49 attack trials (so the IDS detector node was alive and
polling); the frozen XGBoost fired in only 4/49 (the intended STEP 4 degradation finding).
The interlock never tripped. Two explanations are NOT distinguishable from the saved files
(both leave reg4 ≡ 0):
- REAL: the watchdog read the SPOOFED low level/pump (≤77 / 0) and therefore correctly did not
  trip — i.e. the sensor-spoofing FDI attack blinds the level-based interlock. If so the overshoot
  is expected and the run is valid; resume it, then add a level-only-interlock comparison.
- HARNESS: the watchdog reads the PLC on its own netns (PLC_IP on loopback, bypassing the ARP
  MITM) and so should have seen the TRUE 117 / pump 1 and tripped; its not tripping would then be
  a harness fault (watchdog not polling/writing during the trial, or its trip blocked).
Deciding needs ONE container-level check (what the watchdog actually reads, and that exactly one
is running), which this read-only pass did not do. Awaiting that before fix-or-resume.

## RESOLUTION 2026-12-24 — HARNESS fault (not REAL, not off-path violation)
The user-approved container-level check (`analysis/phase29/step4_live_interlock_check.sh`; raw
log + three captured views in `figdata14/step4/diag/live/`) settled it as the HARNESS case:
- `bring_up` ran `--force-recreate plc` (plc only); IDS shares plc's netns (network_mode:
  service:plc), so recreating plc alone left IDS on a STALE/destroyed namespace.
- The watchdog printed its banner then crashed on its first read:
  `ConnectionException: Failed to connect[172.20.0.10:502]` ([Errno 101] Network is unreachable).
  bring_up's readiness wait only greps the banner, so every condition ran with a DEAD interlock.
- During a live attack trial the interlock read path returned ConnectionException on 100% of
  samples — it read NOTHING, so it did NOT read forged values (rules out the off-path concern /
  branch "stop and tell"). reg9 (heartbeat) was FROZEN.
- Positive control P1 (no attacker, true level 120, pump on, watchdog as bring_up leaves it):
  NO TRIP. Positive control P2 (plc+ids recreated together -> fresh netns, same watchdog): reg9
  ADVANCING, TRIPPED at true level 96 cm. So the interlock LOGIC is correct; only the STEP 4
  harness wiring was broken.

Action taken: archived run1 as `figdata14/step4_run1_no_interlock/` (nothing deleted; never used
for containment); fixed `step4_conditions.sh` (recreate plc+ids together; per-trial single-
interlock + reg9-advancing assert; after-trial alive-or-tripped assert; per-block positive
control; corrected smoke criteria); switched STEP 4 to the STEP 2 level-only interlock (arm L).
Dated amendment: `analysis/phase29/PREREG_step4_uncalibrated_conditions.md`.
