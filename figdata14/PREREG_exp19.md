# PREREG -- Experiment 19: environmental robustness sweep (reviewer item 19)
Pre-registration (Phase 2.9, reviewer item 19). Written BEFORE the full campaign. LIVE campaign on
the Exp14 combined-defense harness with a per-trial randomized reset. No commit, no push until the
user approves. Does NOT touch the cross-channel detector logic (combined_monitor.py), the interlock,
watchdog.py, the deployed detector (eval_light*/live_detectors), figdata12 results, certs/, or any
tag. The docker-compose.yml is NOT modified; an additive override file is used instead.

## Motivation
The nominal testbed fixes three environmental parameters: redundant-sensor noise +/-1 cm, flow
pump 2 / drain 1 cm/s, and network delay 0. Reviewer item 19 asks whether the layered defenses
hold when each is varied WIDER than nominal, one axis at a time. Measured defenses: cross-channel
detection (recall + benign false alarms), interlock containment (overflow < 100 cm), warning time,
and the Eq.(2) overshoot margin.

## Parameterization (LIMITED WAIVER -- physics lines only)
Three env-guarded knobs; every default reproduces the stock nominal physics byte-for-byte when the
env var is unset:
  - PLC_NOISE_CM  -> reg6 (redundant sensor) noise amplitude. plc/plc_server.py, the single physics
    line that sets REG_SENSOR_B: random.choice([-n,0,0,n]) with n = PLC_NOISE_CM (default 1, i.e.
    the stock random.choice([-1,0,0,1]); P(0)=0.5, symmetric +/-n otherwise). reg0 (primary) stays
    true_level - bias, unchanged.
  - PUMP_RATE_CM, DRAIN_RATE_CM -> flow rates, behind shared/config.py env reads (defaults 2, 1).
    These constants are consumed ONLY by plc/plc_server.py (the analysis residual models carry their
    own hard-coded 2/1), so varying flow stresses the plant while the detectors stay tuned to
    nominal -- the intended robustness test.
No detection/interlock/watchdog code is touched. Built as a NEW image tag plc:exp19 (stock plc
images are not overwritten) and wired via docker-compose.exp19.yml (additive override).
  - Network delay -> netem on the OPERATOR (hmi) channel eth0, applied by a NET_ADMIN sidecar that
    shares the hmi netns (no change to the hmi image or compose). Off-path IDS read path (ids netns)
    is not impaired.

## Conditions (one axis at a time; the other two held nominal)
Nominal (noise 1 / pump 2 drain 1 / delay 0) is CITED from Exp14, not rerun.
  noise:  {2, 3} cm                         (pump 2 drain 1, delay 0)
  flow:   pump {1, 3} cm/s                   (drain 1, noise 1, delay 0)
  delay:  {30+/-10 ms + 2% loss, 100 ms}     (noise 1, pump 2 drain 1)
= 6 non-nominal conditions.

## Fixed detector / interlock config (NOT swept)
Cross-channel tau = 5 cm (= SENSOR_MARGIN), K = 1. Interlock SAFETY_LIMIT = 95 (= TANK_MAX -
SENSOR_MARGIN), SAFE_RELEASE_CM = 70. Stuck-sensor N = 3. Monitor mode = combined, fault = none
(NO monitor-side fault: the off-path read is clean; only the environment changes). Attack =
multi_reg (deployed FDI) for attack arms; attack = none for benign arms. Onset LEARN = 8 s,
DUR = 45 s, per-trial reset band L0 in [45,65] cm.

## Trials
Per non-nominal condition: 1 attack arm (multi_reg, N=30) + 1 benign arm (none, N=30).
6 conditions x 2 arms x 30 = 360 trials. Output under figdata14/exp19_<arm>/ (ground/hmiview/
ticks/summary per trial + metrics.csv).

## Per-trial metrics (metrics.csv; Exp14 columns + noise,flow,delay)
  cross-channel: cc_alarm, cc_latency_s      (recall on attack arms; benign FP on benign arms,
                 trial-level any-alarm AND row-level from the tick trace)
  containment:   peak_cm, overflow95/100/120 (contained = peak < 100 cm)
  warning time:  (time true level first crosses 95 cm) - (cc first-alarm time), from the tick trace
  Eq.(2) margin: 100 - peak_cm (headroom), and measured peak vs predicted 95 + xdot*tau_d
  init_level:    first ground sample after the per-trial reset

## Regression gate (mandatory, before any swept arm)
Run a nominal arm (env UNSET) on plc:exp19 and confirm it reproduces Exp14 nominal:
benign 0/30 false-latch, attack containment 30/30, comparable peak distribution. If it does NOT
reproduce nominal behavior, STOP and report -- do not run the sweep.

## Expected failure modes (hypotheses, kept as-is whatever the result)
  - noise 2,3: benign reg6 noise raises the benign cross-channel residual rho = x_r - x_o toward
    tau=5 (nominal pooled benign |rho| max = 3 cm, margin 2 cm). Combined with the ~10 Hz/1 Hz
    sampling skew on benign ramps, higher noise is expected to erode the margin and may produce
    benign false alarms. Primary stress of the detector.
  - flow pump 3: Eq.(2) peak = 95 + xdot*tau_d grows with the fill rate -> larger overshoot above
    100, shorter warning time, narrower containment margin. Detector recall unaffected
    (rate-independent). flow pump 1 (slower) should widen the margin.
  - delay 30/100 ms + loss: added latency/jitter/loss on the operator channel -> possible longer
    cc_latency and a lagged x_o; benign false alarms unlikely from delay alone.

## Output / honesty
Writes only figdata14/exp19_*/ and figdata14/exp19/ (analysis). Every number from the live harness
on the raw per-trial files; no number typed by hand. Keep ALL negatives (if higher noise breaks
benign FP, or faster flow breaks containment, report it plainly). Report a per-condition table:
cross-channel recall, benign FP (trial + row), containment (overflow100), warning time, Eq.(2)
margin -- each vs the cited Exp14 nominal.
