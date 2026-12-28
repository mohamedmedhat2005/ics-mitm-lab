# PREREG -- Experiment 14: LIVE combined defense under x_r (off-path channel) compromise

Pre-registration written BEFORE any run (Phase 2.9, reviewer item 14). Reviewer asked that
the paper's Table VII (compromise of the off-path reading x_r), currently EMULATED/offline, be
run LIVE, including the combined rule and a live "interlock-alone" column for comparison.

## Hypothesis
With the off-path reading x_r compromised (negative bias / delay / slow drift / frozen), the
COMBINED defense (cross-channel-alarm-forced latch OR stuck-sensor rule) contains the tank
below 100 cm, except where structurally blind. Predicted from the offline Table VII /
task_g3.py / stuck_sensor_check.py (to be CONFIRMED or REFUTED live, reported either way):
  - negative bias, delay, drift: combined contains (overflow100 ~ 0/30).
  - frozen: cross-channel is blind; the stuck-sensor rule catches it; combined contains.
  - the limit-only (interlock-alone) column degrades under negative bias / delay / drift /
    freeze (trips late or never on the faulted x_r) -- this is the live two-column trust
    envelope the reviewer asked for.

## What is injected, and where (scope)
A FAULT is applied to the monitor's x_r read ONLY, in software, AFTER the Modbus read and
BEFORE the detection logic. The PLC registers, the operator view x_o, and the pump/valve
write path are never touched. This mirrors the offline perturb(g_level) in
analysis/phase29/compromised_channel.py, done causally/online. x_r = max(reg0, reg6),
identical to analysis/phase2/samp_interlock.py's logged ground truth.

Faults (online/causal equivalents of compromised_channel.perturb):
  - bias b   : x_r_eff = x_r + b          (whole trial; b<0 here)
  - delay d  : x_r_eff(t) = x_r(t-d)       (ring buffer; 1 Hz grid => d samples)
  - drift r  : x_r_eff = x_r_onset + r*(t-onset)   for t >= LEARN
  - freeze   : x_r_eff = x_r_onset         for t >= LEARN

## Fixed configuration (unchanged from prior work; NOT tuned here; makes numbers comparable)
  - Attack profile: multi_reg (analysis/phase27/fdi27.py), LEARN=8 s, DUR=45 s, setpoint rand 60-80.
  - Cross-channel: tau = 5 cm, K = 1, residual = x_r_eff - x_o, strict >.
  - Stuck-sensor: pump==1 AND x_r_eff not increased for N = 3 consecutive seconds.
  - Limit-only: trip when x_r_eff >= L_max - delta = TANK_MAX_CM(100) - SENSOR_MARGIN(5) = 95.
  - Combined latch: REG_SAFETY=1 when (cross-channel alarm) OR (stuck-sensor alarm).

## Sole-trip-source setup (how prior numbers stay valid)
  - analysis/phase29/combined_monitor.py is the SOLE live latch-forcing defense in these arms.
  - defense/watchdog.py (stock SIS, SAFETY_LIMIT>=95) is NOT run as a trip source. Its code is
    UNCHANGED; its prior campaigns (figdata13/n100, figdata14/n100_*) are untouched. These are
    NEW outputs under figdata14/exp14_<arm>/ with a new monitor, not a re-run of anything.
  - PLC image = default stale plc:latest (reg9 absent, INTERLOCK_FAILSAFE inert), so there is
    NO hidden PLC-side self-trip competing with the monitor. Both watchdog.py and the PLC-side
    fail-safe are inert in these arms, by configuration (confirmed live in STEP-1 smoke).
  - The monitor reads x_r off-path over the bridge (validated == in-netns samp.csv in smoke),
    reads x_o via `docker exec <hmi> tail`, and forces the latch via a LOOPBACK write inside
    the ids container (docker exec, 127.0.0.1:502) that the HMI<->PLC ARP-MITM cannot intercept.

## Independent per-trial initial condition (no cross-trial level carryover)
  - Before every trial (BEFORE onset), the tank's true_level is driven to a randomized target
    L0 in [45, 65] cm by reset_level() in fullstack_exp14.sh, using ONLY the plant's own
    pump/valve dynamics commanded via PLC-loopback register writes (same path as reset_latch);
    no edit to plc_server.py / detector / watchdog / attacker / paper numbers.
  - Rationale: the per-ARM restart (docker compose restart plc ids) alone does NOT prevent
    WITHIN-arm carryover. Measured on the pre-fix run (kept as evidence under
    figdata14/_carryover_contaminated_20261227/): limit-only-bias trials started depressed at
    60-74 cm, and combined-bias trials started anywhere in 31-102 cm -- several >= 100, which
    inflates overflow100 as a carryover artifact rather than a defense failure. The per-trial
    reset breaks this: start level becomes independent of the previous trial's end level.
  - The always-on benign operator loop (hmi_ctl.py, want_pump = level < setpoint) is held
    PASSIVE during the reset by a temporary setpoint it cannot act on (0 while draining,
    120 while filling), restored to the trial setpoint at the end. L0 << trip(95), so no
    interlock/limit can trip during the reset; it completes before the ground sampler and
    monitor start. Recorded per trial as init_level (first off-path ground sample).
  - Validated 2026-12-27 (figdata14/_reset_validation_20261227/): reset drives BOTH directions
    to target independent of prev-trial end (e.g. prev_end 28 -> start 68; prev_end 83 -> 51).

## Arms (n = 30 trials each)
For each of the four faults (plus both drift rates), two modes = a live two-column envelope:
  { bias_-5, delay_2s, drift_0.5, drift_1.0, frozen } x { limit-only, combined }  = 10 arms
  + benign_ctrl (no attack, no fault, combined mode -- measures benign false latch)   =  1 arm
  Total: 11 arms x 30 = 330 trials. Est. ~70 s/trial => ~6.5 h wall time.
  Fault parameters: bias = -5 cm; delay = 2 s; drift = 0.5 and 1.0 cm/s; freeze (no param).
  (Secondary, only if time permits and separately flagged: bias -2 cm; benign+fault sub-arms.)

## Per-trial metrics (figdata14/exp14_<arm>/metrics.csv)
trial, setpoint, mode, fault, fault_param,
peak_cm, overflow95 (peak>=95), overflow100 (peak>=100 == NOT contained), overflow120,
cc_alarm (0/1), cc_latency_s, stuck_alarm (0/1), stuck_latency_s,
latch_forced (0/1), latch_time_s, trip_source (cc|stuck|both|limit|none),
benign_false_trip (0/1; benign arm), attacker_learned (0/1),
init_level (first off-path ground sample after the per-trial reset, cm).
Raw per-trial retained (hard rule): ground_<t>.csv (samp), hmiview_<t>.csv, ticks_<t>.csv,
summary_<t>.json.

## Primary outcome
Per arm: overflow100 k/30 (contained = peak < 100) with a 95% Clopper-Pearson interval, plus
cc-vs-stuck attribution and detection/latch latencies. Benign arm: false-latch k/30 (expect 0).
Every number from a script run in-session with raw per-trial logs; negative results kept as-is,
never reconciled away. Any deviation from the offline prediction is reported, not hidden.

## Files (STEP 1)
  - figdata14/PREREG_exp14.md               (this file)
  - analysis/phase29/combined_monitor.py    (NEW live node; host-side; loopback latch; --mode,
                                              --latch, --fault, --fault-param)
  - analysis/phase29/fullstack_exp14.sh     (NEW harness; copy of fullstack_n100_profile.sh,
                                              watchdog NOT trip source; out figdata14/exp14_<arm>/)
Not touched: cross-channel detector logic, defense/watchdog.py, plc/plc_server.py,
docker-compose.yml, git tags, certs/keys, untracked leftovers.
