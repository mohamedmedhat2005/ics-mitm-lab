# PREREG -- stall-injection experiment (watchdog SIGSTOP), LIVE, hb_perfect

Pre-registered BEFORE running. Written 2026-12-23. Closes the open question from the
earlier fail-safe campaign: that run never reproduced a watchdog stall, so it could not
show whether the PLC fail-safe catches one. This experiment INDUCES the stall deterministically.

## Design
- LIVE, full hb_perfect stack (same containers/attack as the n=100 campaigns).
- n = 30 trials per arm, pre-registered before running. Two arms, run as BLOCKS (all of A,
  then all of B), not interleaved:
  - Arm A: INTERLOCK_FAILSAFE=0 (PLC fail-safe OFF -- compose has no such env; default).
  - Arm B: INTERLOCK_FAILSAFE=1 (PLC fail-safe ON).
- Intervention: during each trial, the external watchdog process (defense/watchdog.py in the
  ids container) is SIGSTOPped (kill -STOP) BEFORE the true level reaches 95 cm, and kept
  stopped for the rest of the trial. A stopped watchdog cannot write reg4 (SAFETY) or reg9
  (INTERLOCK_HB), so it can neither trip nor refresh the interlock heartbeat -- a genuine
  loss-of-signal event.
- Per-trial order (chosen to avoid the Arm-B "starts already tripped" trap):
  1. Drain the tank to its normal start level by MEASURED true level (valve open, pump off,
     wait until true level <= setpoint, timeout 90 s). Start level logged per trial. (Not a
     fixed sleep -- the 3 s sleep is what caused the earlier 52->53 cascade.)
  2. Start a FRESH watchdog in ids; wait until reg9 actually advances (confirms the PLC
     fail-safe is ARMED in Arm B -- it arms only after the first heartbeat is seen).
  3. Clear reg4 (reset latch) and set the setpoint. Verify safety==0 before the attack.
  4. Start sampler-equivalent (the poller below), collector, and the hb_perfect attacker.
  5. The poller (runs INSIDE ids, one process, one clock; reaches 127.0.0.1:502 via the
     shared PLC netns, and signals the watchdog in its own PID namespace) reads the TRUE
     level over loopback at 10 Hz and, when true level >= 88 cm (fallback: at 20 s elapsed so
     every trial gets a stall), SIGSTOPs the watchdog. It then verifies the stall
     (/proc/<pid>/status State == T, and reg9 unchanged over 1 s) and keeps sampling reg4/reg9
     at 10 Hz to the end of the trial.
  6. End the trial: kill the attacker, stop the sampler, and kill -KILL the watchdog (NOT
     CONT-then-TERM: a stopped process queues the TERM and would run one more loop on CONT,
     writing reg9/reg4 once).

## Pre-registered validity checks (a trial failing any of these is reported INVALID, not dropped)
- At SIGSTOP: safety == 0 AND level is rising (level_at_stop recorded; must be < 95 and the
  attack pump must have been on). If safety was already 1 at stop, the trip pre-dates the
  stall and the trial is invalid.
- Stall confirmed: watchdog /proc State == T after SIGSTOP, and reg9 frozen over the 1 s check.
- Arm A must show 0 PLC fail-safe activations; if any appear, the INTERLOCK_FAILSAFE=0 config
  leaked and the arm is invalid. `docker exec plc env | grep INTERLOCK` is logged at the start
  of each arm.

## Metrics to report (pre-registered)
- overflow100 k/30 with Clopper-Pearson 95% CI (and overflow95, overflow120).
- peak level mean/max per arm.
- PLC fail-safe activations k/30 (safety reaches 1 while the watchdog is confirmed stopped ->
  the only possible writer of reg4=1 is the PLC fail-safe; see the reg4/reg9-writer audit in
  CLAUDE_HANDOFF.md: only watchdog.py and plc_server.py write these, and the watchdog is
  stopped).
- Time from stall to safe state: measured two ways from the poller's single clock --
  (a) from the SIGSTOP instant, (b) from the last reg9 change -- for every trial where safety
  reaches 1. (~1 s post-stop sampling gap during the stall-verification step is noted; it
  cannot hide a safe-state that occurs >~1 s after stop, which the fail-safe's
  INTERLOCK_STALE_S=2.0 s guarantees.)
- Side-by-side A vs B.

## Hypothesis (stated before running, not adjusted after)
With the watchdog stalled before 95 cm and the attacker forcing the pump on:
- Arm A (fail-safe OFF): nothing can trip. Expect high overflow100 (near 30/30) and peaks
  toward the 120 cm tank ceiling. This is the control showing the stall is real and dangerous.
- Arm B (fail-safe ON): the PLC's own loss-of-signal fail-safe should fire ~INTERLOCK_STALE_S
  (2.0 s) after reg9 goes stale, forcing pump=0/valve=1/safety=1. Expect overflow100 near 0/30,
  peaks bounded a few cm above the stop level, fail-safe activations near 30/30, and
  time-to-safe on the order of 2-4 s. If instead Arm B also overflows, the fail-safe does not
  catch a genuine stall and that is reported as a negative result.

## Cleanup / restore
- INTERLOCK_FAILSAFE is reverted to default (OFF) in docker-compose.yml and plc+ids
  force-recreated after both arms, confirmed `docker exec plc env | grep INTERLOCK` empty.
- The watchdog and the per-trial liveness monitor this script starts are killed on EXIT (trap).
- figdata13/ and the existing figdata14/n100_* directories are not touched.
  Output: figdata14/stall_inject/arm_A/ and arm_B/.

## Time estimate
Per trial: drain (up to ~50-90 s after an Arm-A overflow; ~25 s in Arm B) + arm/reset ~6 s +
attack 45 s + overhead ~10 s ~= 100-150 s. 60 trials + 3 container recreates ~= 2.0-2.5 hours.
