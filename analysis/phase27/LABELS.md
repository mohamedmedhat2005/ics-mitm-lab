# Phase 2.7 dataset — label rules and schema

Collected by `analysis/phase27/collect.sh` + `collector.py` at **1 Hz** from the HMI
vantage. One CSV per recording under `figdata12/<split>/` (`train/` or `heldout/`).
Splits come from SEPARATE collection runs so held-out recordings are genuinely new.

## Columns (collector.py)
`ts_epoch, iso_time, session, t_rel, level, pump, valve, setpoint, latch, heartbeat, redundant, label`

- `level,pump,valve,setpoint,latch,heartbeat` = the **operator view** (reg0..5), read with
  the liveness monitor's exact request shape, so during an attack it is the SPOOFED view.
- `redundant` = reg6, an independent ground-truth level. For every attack profile EXCEPT
  `multi_reg` it passes through unspoofed, so `level - redundant` is the core attack signal.
  `multi_reg` also rewrites reg6 to track the spoof (residual -> ~0): the hardest case.

## Label rules
- `label = 0` (benign) for every row of a benign recording.
- Attack recording: `label = 1` only for rows at `t_rel >= attack_onset`, where
  `attack_onset = launch_delay + LEARN_SECONDS` (the attacker spends LEARN_SECONDS passing
  traffic through untouched; those early rows are genuinely normal and stay `label = 0`).
  Rows before the onset are `label = 0`; rows at/after are `label = 1`.
- No watchdog/interlock runs during collection: we capture the raw attack telemetry for the
  detector, which is an independent layer. (The interlock's effect is evaluated separately in
  Phase 2.4/2.5.) Consequence: the real tank overflows; the operator view stays plausible.
- Rows where the PLC was unreachable (e.g. during a `restart` benign recording) keep the row
  with empty register fields and the recording's label — a real "sensor gap" the model must
  tolerate, not a hidden attack.

## Recording types (session name encodes class_type_rep)
Benign: `baseline` (HMI control only), `setpoint` (periodic setpoint changes),
`operator` (manual valve actions), `restart` (PLC restarted mid-recording), `netem`
(added latency/jitter/loss on the PLC link).
Attack (all drive a real overflow; differ in how they evade a detector):
`low_slow` (duty-cycled pump -> slow drift), `noise_match` (spoofed level carries process-
matched Gaussian noise), `poll_sync` (pure response rewriting, forged heartbeat, no injected
packets), `multi_reg` (also spoofs reg6 -> residual ~0), `hb_perfect` (heartbeat forged at the
real wall-clock cadence).

## Randomization (per recording)
setpoint/start level in [55,88], duration in [90,150] s (attacks [100,150]), attack onset in
[23,43] s, low_slow duty cycle on in [0.6,1.4] s / off in [1.5,3.0] s. Seeds are not fixed
(real-time process), so every recording differs; raw CSVs are the record of truth.
