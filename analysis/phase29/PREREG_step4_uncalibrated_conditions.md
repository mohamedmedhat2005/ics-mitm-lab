# Pre-registration — STEP 4: conditions never used for calibration

Registered: 2026-12-23, BEFORE any STEP 4 trial and BEFORE looking at any STEP 4 result.
Branch phase29. No result may change this file.

## Frozen detector settings (identical to deployment, NOT retuned for these conditions)
tau = 5 cm, K = 1, the deployed XGBoost model + its deployed threshold, interlock at 95 cm,
multi_reg forging profile, the live detector node. None of these is changed for any condition.

## Conditions (30 attack + 10 benign trials each; attack trials interleaved, seed=45)
- **A** — pump rate 1 cm/s (slower than the 2 cm/s used for calibration).
- **B** — pump rate 3 cm/s (faster).
- **C** — normal pump rate (2 cm/s), setpoint drawn from 45–55 cm (outside the 60–80 cm band
  used before).
Pump rate / setpoint are changed through a MOUNTED copy of `shared/config.py` (bind mount, the
file in the repo is NOT edited). The active value is verified inside the PLC container each
trial (read `PUMP_RATE_CM` / the running setpoint) and the verification is logged.

## Pre-registered quantitative predictions (written before running)
Model constants (from main.tex Eq. (2)=eq:peak and Eq. (3)=eq:warn): L_max = 100 cm, delta = 5
cm (interlock threshold = 95 cm), tau = 5 cm, K = 1, sample period T_s = 1 s.

Eq. (2) peak, CALIBRATED PREDICTION (not a proven bound): `x_peak ~= 95 + xdot * tau_d`, where
`tau_d` (poll + processing + actuation, T_p+Delta+T_a) is calibrated from a single OBSERVED
baseline peak: at xdot = 2 cm/s the measured max multi_reg peak is 97.0 cm
(`figdata13/n100/metrics.csv`), giving `tau_d = (97.0-95)/2 = 1.0 s`. This is a point estimate
from one observed peak; a measured peak does NOT prove a worst-case delay, so tau_d may be larger
under an unlucky phase (cf. STEP 1's aliasing finding, where the realised miss delay varied with
phase). The predictions below are therefore calibrated predictions to be compared against the
measurement, not upper bounds:
- A (xdot=1): x_peak ~= 95 + 1*1.0 = **96.0 cm** (calibrated prediction)
- B (xdot=3): x_peak ~= 95 + 3*1.0 = **98.0 cm** (calibrated prediction)
- C (xdot=2): x_peak ~= 95 + 2*1.0 = **97.0 cm** (calibrated prediction; independent of setpoint)

Eq. (3) warning time: `T_warn ~= (90 - xbar_o) / xdot` (the -(K-1)T_s term is 0 at K=1), with
`xbar_o` the spoofed operator baseline (~ the setpoint). Predicted (nominal setpoints):
- A (xbar_o ~= 76 cm, xdot=1): T_warn ~= (90-76)/1 = **14.0 s**
- B (xbar_o ~= 76 cm, xdot=3): T_warn ~= (90-76)/3 = **4.7 s**
- C (xbar_o ~= 50 cm, xdot=2): T_warn ~= (90-50)/2 = **20.0 s**
Prediction error is reported as |measured - predicted| using the per-trial measured xbar_o.

## Primary metrics (reported in STEP 5)
Per condition: detection k/30 + CP CI, benign false alarms k/10 + CP CI, warning time (median,
P95, max), interlock trips k/30, readings >=100 cm k/30, and peak / warning prediction error.
**Condition B may break containment (predicted peak 98 cm is below 100 but margin is thin); if
any trial reads >=100 cm it is reported plainly, not suppressed.**

## Pre-registered validity checks (INVALID only if one fails; reason recorded)
V1. The mounted `PUMP_RATE_CM` active in the PLC container equals the condition's rate.
V2. For C, the running setpoint is within 45–55 cm.
V3. Exactly ONE detector node and ONE interlock instance running.
V4. The attacker actually ran (attacker_learned marker present) for attack trials.
V5. Start level within the start range (never above it).
V6. Ground trace, detector log, interlock log all non-empty.
A trial is NEVER invalid because of its outcome. Up to 5 replacements per condition appended.

## Stopping / safety
Frozen thresholds, no mid-run change, fixed seed. Cleanup on EXIT restores the real
`shared/config.py` (unmount) and normal containers. Stop if free disk < 3 GB. No new trial
after 02:40 Cairo. If the night is short, Step 4 may stay incomplete; n in Steps 2–3 is never
lowered to make room, and the reached n is reported.

## AMENDMENT 2026-12-24 (before any STEP 4 trial; no result seen)
Registered before the STEP 4 smoke or any STEP 4 trial was run. Three procedural additions,
none of which changes a detector setting, a prediction, or a validity criterion's intent:
1. **Invalid-run guard (same as STEP 3).** The campaign stops if 3 trials in a row are invalid,
   or if more than 5 trials in one condition are invalid; the reason is written to
   `figdata14/step4/STATUS.md`. This operationalises the existing "up to 5 replacements per
   condition" rule as a hard stop so a broken condition cannot run indefinitely.
2. **Explicit start-level drift check (operationalises V5).** Each trial logs the fill-and-drain
   start level and the setpoint; if `|start - setpoint| > 3 cm` the trial is marked INVALID
   (`drift_ok=0`) and the guard counts it. This is checked every trial, i.e. every block, and
   confirms no level drift accumulates between trials after a trip drains the tank (the drain-
   only-reset drift found in STEP 3).
3. **Per-block pump-rate record (operationalises V1).** The active `PUMP_RATE_CM` read inside the
   PLC container at each condition bring-up is appended to `figdata14/step4/<cond>/rate_check.csv`
   (bring_up already aborts the condition on a rate mismatch); this gives a citable per-block
   record that the intended rate was active.

Run context: STEP 4 is run in daytime 2026-12-24 after STEP 3 reached 30 valid/arm; per the
operator's instruction the overnight 02:40 cutoff no longer applies (DEADLINE unset), so the
02:40 line above is inactive for this run. All other pre-registered items are unchanged.
New metrics.csv columns: `start_cm, setpoint, drift, ..., drift_ok, valid`.

## AMENDMENT 2026-12-24 (STEP 4 run2 — after run1 was found INVALID; harness fault)
Honesty note: run1's interlock behaviour WAS observed before this amendment, but run1 is a
harness fault, not a result: its interlock never read the PLC, so it carries no valid interlock
or containment data. This amendment changes the harness and the interlock arm; it does NOT change
any detector setting, the forging profile, tau, K, the model, or the peak/warning predictions.

**Why run1 is void.** In run1 the interlock (`defense/watchdog.py` in IDS, which shares the PLC
netns via `network_mode: service:plc`) was DEAD for the whole run. `bring_up` ran
`up -d --force-recreate plc` (plc only), which destroyed the namespace IDS was attached to; the
watchdog printed its banner then crashed on its first read (`ConnectionException ... Network is
unreachable`), and bring_up only waited for the banner. Proven live by
`analysis/phase29/step4_live_interlock_check.sh` (raw: `figdata14/step4/diag/live/`): the
interlock read path returned ConnectionException on 100% of samples (it read NOTHING, not forged
values — so this is NOT an off-path-design violation), reg9 was frozen, a no-attacker drive to
120 cm did NOT trip (P1), and the SAME watchdog with a fresh netns tripped at 96 cm (P2). run1
data archived unchanged as `figdata14/step4_run1_no_interlock/` with
`WHY_STOPPED.txt`; it is NEVER used for containment/interlock results.

**run2 interlock = STEP 2 level-only (arm L).** STEP 4 now uses `defense/watchdog_levelonly.py`
(trip when `max(reg0,reg6) >= 95`, pump ignored), the same arm-L interlock validated in STEP 2,
because STEP 2 showed the arm-G pump==1 guard DELAYS trips (8/30 arm-G delays > 1 s, max 7.94 s,
vs arm-L max 0.51 s; `analysis/phase29/STEP2_FINDINGS.md`). No valid STEP 4 interlock data
existed when this was decided (run1's was dead). All detector settings stay frozen.

**run2 harness hardening (operationalises V3 + the netns fix).**
1. `bring_up` recreates **plc AND ids together** (`--force-recreate plc ids`) and then verifies
   `ids` points at the current plc netns (aborts the condition if stale). INTERLOCK_FAILSAFE=0 is
   re-checked at the PLC.
2. **Before every trial:** start exactly one level-only interlock and assert `count==1` AND reg9
   (interlock heartbeat) is advancing; one repair attempt, else the campaign stops (harness fault).
3. **After every trial:** assert the interlock process is still alive OR tripped (reg4==1 in the
   trial's true ground trace); if it died without tripping the trial is INVALID (harness), and the
   per-poll interlock log `ilog_<tag>.csv` + `wdout_<tag>.txt` are saved.
4. **Start of every block:** a positive control — with NO attacker, drive the true level to >=95
   with the pump on; the interlock MUST trip (reg4->1), else the whole campaign stops. Logged to
   `rate_check.csv`.
5. **Validity never depends on whether the interlock tripped during an attack trial** (V-checks
   unchanged in intent; the trip outcome is a measured result, not a validity gate).
6. **Smoke criteria corrected (run1's smoke wrongly passed on "pred json exists" despite every
   condition overflowing to >=100 cm behind the dead interlock).** Smoke now requires the
   positive control to trip for all three, and conditions **A and C** to show an attack-trial
   interlock trip with peak **< 100 cm**; **B** (3 cm/s) is reported, not gated (larger per-tick
   overshoot expected). New per-trial files: `ilog_<tag>.csv`, `wdout_<tag>.txt`.
