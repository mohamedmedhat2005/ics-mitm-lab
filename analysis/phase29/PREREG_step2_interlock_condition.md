# Pre-registration — STEP 2: live test of the interlock trip condition (level AND pump==1 vs level-only)

Registered: 2026-12-23, before any STEP 2 trial. Branch phase29. No result may change this file.

## Nature of this test
This is a **component test of the interlock TRIP CONDITION**, not a repeat of the hb_perfect
attack campaign. The pump register is driven by a controlled injector that is the ONLY writer of
pump/valve (no attacker forging, no operator controller), reproducing trial 52's measured pump
cadence so the interlock's `pump==1` guard is exercised against a known aliased pump signal.
Realised injector values (smoke, measured from the injector's own per-edge log inj.csv):
commanded duty 0.50 and cycle 0.513 s (target 0.511 / 0.5031; the ~2% cycle excess is per-cycle
modbus write latency, the same latency the real 0.5 s attacker loop had). The instrumented
interlock's poll period stayed 0.502 s with the extra per-poll logging (unchanged from the
0.5 s base sleep). NOTE: the pump on-fraction read from the 10 Hz ground trace is itself aliased
against the toggle (~0.33 in smoke); the faithful duty is the 0.50 measured from inj.csv.

## Hypothesis
Trial 52's missed trip (see FINAL_REPORT §9.3/§9.5 correction, 2026-12-23) is caused by the
`pump==1` guard in the interlock being phase-locked against a ~2 Hz pump toggle whose period
(~0.5031 s) nearly equals the interlock poll period (~0.5029 s). Dropping the `pump==1` guard
(level-only) should remove the aliasing miss without introducing benign false trips.

## Arms (n=30 each, interleaved in a random order fixed by seed=52)
- **Arm G** — current interlock: trip when `max(reg0,reg6) >= 95 AND pump == 1`.
  Uses `defense/watchdog_logged.py`, which has the SAME trip condition as `defense/watchdog.py`
  (verified line-for-line) and additionally logs the level+pump it saw at every poll. The
  original `defense/watchdog.py` is NOT edited.
- **Arm L** — level-only interlock: trip when `max(reg0,reg6) >= 95` (pump ignored).
  Uses a SEPARATE copy `defense/watchdog_levelonly.py`. `defense/watchdog.py` is NOT edited.

## Fixed conditions (identical across arms)
- `INTERLOCK_FAILSAFE=0` (fail-safe off, verified in the PLC container per trial).
- Same start level both arms: tank drained into the start range (setpoint- e.g. 72 cm region)
  before every trial; never start above the start range (trial-53 rule).
- Pump driven ONLY by `analysis/phase29/pump_alias_injector.py` (runs inside the PLC via
  loopback): it alternates `REG_PUMP` with the trial-52 cycle (0.5031 s) and duty (pump-on
  fraction 0.511 measured in `trial52_alias_replay.py`), holding `REG_VALVE=0` so the level
  climbs, with a RANDOM start phase per trial (phase logged). To isolate the interlock trip
  CONDITION against this controlled aliased pump signal, the operator controller (`hmi_ctl.py`)
  and the attacker forging stack are OFF; the injector is the sole writer of pump/valve. The
  injector stops when it reads `REG_SAFETY==1` (a trip) so the post-trip drain is clean.

## Recorded per trial (saved immediately)
- 10 Hz ground trace `ground_<arm>_<t>.csv` (t_rel, true level=max(reg0,reg6), pump, safety).
- Full interlock log `ilog_<arm>_<t>.csv`: one row per poll = (wall_ts, t_rel, level, pump
  seen at that poll, tripped 0/1), i.e. the pump value seen at every poll.
- Per-trial JSON with: missed_trip (0/1), max_reading, any reading>=100, crossing time,
  trip time, crossing-to-trip delay, pump start phase, validity verdict.

## Primary metrics (reported in STEP 5)
Per arm: missed trips k/30, readings >=100 cm k/30, crossing-to-trip delay (median, P95, max),
all with Clopper-Pearson 95% CIs. Arm L additionally: 10 benign trials — false trips k/10 + CI.

## Pre-registered validity checks (a trial is INVALID only if one fails; reason recorded)
V1. Exactly ONE watchdog instance of the arm's variant is running (counted in the ids netns).
V2. The correct watchdog variant is active (G: `watchdog.py`; L: `watchdog_levelonly.py`),
    confirmed by a marker line in its stdout log.
V3. `INTERLOCK_FAILSAFE=0` in the PLC container.
V4. Start level is within the start range at trial start (not above it).
V5. The pump injector actually toggled (ground trace shows >=1 pump 0->1 and 1->0 while the
    trial ran) — otherwise the aliasing condition was never exercised.
V6. Ground trace and interlock log are both non-empty.
A trial is NEVER marked invalid because of its outcome (missed/caught). Up to 5 replacements
per arm are appended at the end for invalid trials.

## Stopping / safety
Fixed seed, fixed thresholds, no mid-run threshold change. Cleanup on EXIT restores the normal
containers and configuration. Stop if free disk < 3 GB. No new trial after 02:40 Cairo.
