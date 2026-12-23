# STEP 2 findings -- interlock trip condition (component test)

Source: `figdata14/step2/metrics.csv` (70 trials: 30 arm G, 30 arm L, 10 benign L),
per-trial pump cycle / poll period in `figdata14/step2/cycle_poll.csv`.

Arm G = interlock trips on `level >= 95 AND pump == 1`. Arm L = level-only (`level >= 95`).
The injector is the sole pump/valve writer in both arms (no operator, no forging attacker): this
is a component test of the trip condition against a known aliased pump signal, NOT a repeat of
the hb_perfect attack.

## Results (exact wording -- do not overstate)
- Arm G: **0 missed trips** (all 30 trials eventually tripped), **8/30 trials with trip delay
  above 1 s** (median 0.41 s, max 7.94 s), and **2/30 trials in which the level reading reached
  >= 100 cm** before the trip.
- Arm L: 30/30 tripped, median delay 0.20 s, max 0.51 s, 0 delays above 1 s, 0 readings >= 100 cm.
- Benign L: 0 trips (no false trip), max peak 80 cm (never reached 95).

## What is and is not supported
- **The delay difference IS supported**: arm G's trip delay is clearly larger and more variable
  than arm L's (8/30 above 1 s vs 0/30; max 7.94 s vs 0.51 s). The `pump == 1` guard lets the
  aliased pump waveform postpone the trip whenever a poll lands on a pump-off sample.
- **The overflow difference is NOT claimed**: 2/30 (arm G) vs 0/30 (arm L) readings >= 100 cm is
  NOT statistically significant, so we do NOT claim the level-only condition reduces overflow.
- This experiment **supports the aliasing mechanism** (poll period 0.503 s beating against the
  ~0.516 s pump cycle delays the `pump == 1` check) but **does NOT confirm the cause of the
  original trial 52** -- it reproduces a sufficient mechanism, not that trial's specific history.

## Measured timing (per trial: `figdata14/step2/cycle_poll.csv`)
- Injected pump cycle (from the injector's own per-edge log inj.csv), median of per-trial
  medians: **0.516 s** (per-trial range 0.513-0.518 s); target 0.5031 s, the ~2.5% excess is
  per-cycle modbus write latency.
- Interlock poll period (from the per-poll ilog), median: **0.503 s** (range 0.502-0.503 s);
  the extra per-poll logging did not change it from the 0.5 s base sleep.
