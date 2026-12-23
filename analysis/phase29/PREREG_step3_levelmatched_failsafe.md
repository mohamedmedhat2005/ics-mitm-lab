# Pre-registration — STEP 3: level-matched fail-safe stall test

Registered: 2026-12-23, before any STEP 3 trial. Branch phase29. No result may change this file.

## Motivation
The earlier stall-injection arms (`figdata14/stall_inject/arm_A`, `arm_B`) stalled the watchdog
at a median true level of 88 cm (fail-safe off) vs 38 cm (fail-safe on). Because the two arms
stalled at different levels they are not comparable. This step repeats the stall with both arms
stopped at the SAME level.

## Arms (n=30 each, interleaved in a random order fixed by seed=88)
- **Arm OFF** — `INTERLOCK_FAILSAFE=0`.
- **Arm ON**  — `INTERLOCK_FAILSAFE=1`.
Both use the validated MOUNT mechanism (`analysis/phase2/dc.plc_failsafe.yml` bind-mounts the
real `plc_server.py` + `shared/`), not a baked image.

## Fixed conditions (identical across arms)
- Stall trigger: SIGSTOP EVERY watchdog process the instant the TRUE level (max(reg0,reg6))
  first reads >= 88 cm WITH the pump on. Same 88 cm trigger in both arms.
- Start level within 2 cm of the setpoint in both arms (drain/fill to setpoint ±2 before start).
- To avoid the inter-trial drain in the fail-safe arm, a fresh interlock heartbeat (reg9) is
  kept updating until the trial starts, then released.
- hb_perfect forging profile, LEARN=8 s, same DUR both arms.

## Recorded per trial (saved immediately)
- 10 Hz trace `trace_<arm>_<t>.csv`, watchdog stdout `wdout_<arm>_<t>.txt`, per-trial JSON with
  stall level, peak level, response time, any reading>=100, and the validity verdict.

## Primary metrics (reported in STEP 5)
Per arm: level at the stall (median, min, max), readings >=100 cm k/30 + CP CI, response time
(threshold->safe), peak level (median, max). Pre-registered expectation from the 2 s fail-safe
timeout: a stall at 88 cm should peak near 94 cm. The measured value is reported even if worse.

## Pre-registered validity checks (INVALID only if one fails; reason recorded)
V1. Exactly ONE watchdog instance running before the stall (counted in the ids netns).
V2. reg9 was updating before the stall (the fail-safe is armable).
V3. The stall actually fired at true level within [88, 90] cm with pump on (not earlier/later).
V4. Start level was within 2 cm of the setpoint.
V5. PLC `INTERLOCK_FAILSAFE` matches the arm.
V6. Trace and watchdog log non-empty.
A trial is NEVER invalid because of its outcome (contained or overflowed). Up to 5 replacements
per arm appended at the end for invalid trials.

## Stopping / safety
Fixed seed, fixed timeout, no mid-run change. Cleanup on EXIT restores normal containers.
Stop if free disk < 3 GB. No new trial after 02:40 Cairo.

---

## AMENDMENT 2026-12-24 (before the fixed re-run)

Runs 1 and 2 are kept but are NOT primary results:
- run1 (`figdata14/step3_run1_partial/`): 5+5 valid, then the HMI container died
  (ConnectionException to the PLC, no reconnect) and every later trial failed the singleton
  assert. Fixed by `ensure_up` (revive any dead container before each trial) + an end-of-trial
  container check. Reported separately, never pooled.
- run2 (`figdata14/step3_run2_unmatched/`): STOPPED because the arms were not level-matched.
  Root cause: the reset `drain_to` could only drain, so after an FS=1 fail-safe drain the tank
  could not refill and the ON-arm start/stall levels collapsed (80->39); and `SP=rand(60,80)`
  with an 18 s timed fallback stalled the OFF arm below 88. Not a valid STEP 3 result.

Primary result = the fixed re-run (`figdata14/step3/`), n=30 per arm, with these changes,
applied IDENTICALLY to both arms:
1. FIXED start level 78 cm (not 86: a start at 86 could reach 88 before the attack begins; 78 is
   within 2 cm of the intended start band and leaves room for the attack to drive the climb).
2. FILL-AND-DRAIN reset (`level_to`) with the reg9 keepalive running and the safety latch
   released, holding pump and valve off and confirming the level is stable before the trial.
3. NO timed fallback. The interlock is stopped ONLY when, after attack onset, the level is first
   read in 88-90 cm with pump==1 (`stall_poller_window.py`). If that does not happen within 60 s
   the trial is INVALID.
4. metrics.csv is appended (never truncated); a VALID trial writes stall_<t>.json (an invalid one
   does not, so it is retried in a later block). Interleaved OFF/ON in blocks.
5. ensure_up before each trial; end-of-trial check invalidates a trial whose HMI or attacker
   container is down at the end.

VALIDITY depends ONLY on: start level (78 +/- 2 cm), stall level (stopped at 88-90 cm, pump==1,
watchdog State 'T', reg9 frozen, safety 0 at stop), and container state (HMI and attacker running
at trial end). It NEVER depends on the overflow / peak. Stopping guards: 3 invalid trials in a
row, or more than 5 invalid in one arm, stop the campaign and write the reason to the STATUS file.
No new trial after 02:40 Cairo; resumable tomorrow.
