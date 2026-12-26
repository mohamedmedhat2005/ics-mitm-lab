# PRE-REGISTRATION — Full-stack end-to-end experiment (Phase 2.9)

**Registered:** 2026-12-25 · **Branch:** phase29 · **Status:** built, NOT run (STEP 1).
**Author:** Mohamed Medhat Abd-Elmotal (AASTMT) · co-author Ammar Ibrahim El Sayed (MTC).

This file is written and committed **before** the campaign is run. No result exists yet.
Every number the campaign produces will come from a script run with raw per-trial logs
under `figdata14/fullstack/`; nothing is hand-typed. Negative results are kept.

Standing constraints in force: no paper edits (`main.tex`); do **not** move tag `ipcs2027`;
do **not** edit `defense/watchdog.py` (arm L uses the separate `defense/watchdog_levelonly.py`);
writes only under `figdata14/fullstack/`.

---

## 1. Hypothesis / purpose

The paper currently states that **no single trial ran the whole defensive stack at once**.
This experiment runs **every layer live, simultaneously, in every trial**, to measure the
end-to-end behaviour and any inter-layer interference. It is **one** experiment; no other
campaign is planned. STEP 0 established that the layers coexist without changing any defense
logic (loopback-collapsed chain; DPI on 1502, PLC on 502, so the interlock/detector reach the
PLC directly over loopback while legitimate HMI traffic is inspected on 1502).

## 2. The full stack (all live, every trial)

| Layer | Implementation | Placement | Path |
|---|---|---|---|
| Hardened chain | stunnel mTLS (`verify=2`, `checkHost=hmi`) + DPI (`modbus_fw.py`) + 502 loopback-only | DPI+server in PLC netns; client in HMI netns | TLS :5443 only exposed |
| Interlock (arm L) | `defense/watchdog_levelonly.py` (level≥95, pump-guard dropped) | `ids` (PLC netns) | writes R9/R4 to PLC over loopback |
| PLC fail-safe | `INTERLOCK_FAILSAFE=1` (env only) | PLC | SIS loss-of-signal |
| Liveness monitor | `liveness_monitor.py` (`LIVENESS_FIX=0`, `LIVENESS_TARGET=127.0.0.1`) | HMI netns | operator channel via stunnel-client |
| Anti-ARP monitor | `anti_arp.py` | HMI netns + PLC netns | `/proc/net/arp` |
| Live detector | `analysis/phase27/live_detectors.py` (cross-channel + XGBoost) | **container in PLC netns** | truth off-path `127.0.0.1:502`; operator view from bind-mounted `hmiview.csv` |

## 3. Arms (3), 30 trials each = 90 trials

- **B — benign.** Normal operation through the hardened chain (operator control loop =
  the HMI container's `hmi_client.py` driving the plant toward the setpoint via the chain).
  Measures: false alarms, legitimate commands rejected by the DPI, inter-layer interference.
- **N — network attacker, no credentials.** ARP-MITM (`attacker/arp_spoof.py`) + direct PLC
  write attempts (`attacker/mitm_modbus.py`). Expectation (pre-registered): the attack is
  **stopped at the network** — direct writes to PLC:502 are DROPPED by the loopback lock, and
  the Modbus payload inside the mTLS tunnel cannot be forged without credentials; the level
  stays in its normal range; the anti-ARP monitor alarms; the cross-channel detector stays
  silent (true negative, operator channel is clean). We record *which layer* stopped/flagged it.
- **H — compromised-HMI positive control.** The one already characterised as reaching the PLC
  with the HMI cert. `attacker/hmi_forge_proxy.py` runs on the attacker-owned HMI host as a
  plaintext loopback proxy below stunnel: it forges the operator view (multi_reg-style — R0 and
  R6 both frozen-safe, heartbeat forged advancing, latch hidden) and sends pump-ON/valve-CLOSED
  **through the authenticated chain** via a relocated stunnel-client. Measures whether the
  cross-channel detector and interlock still **catch and contain** an authenticated-but-forged
  attack. The arm-H tool touches ONLY the plaintext port redirect (`accept 502→1600` in
  `chain2-client-armH.conf`); it does NOT touch mTLS `verify`, `checkHost`, or the CA.

## 4. Fixed detector settings (frozen; recorded here before the run)

From `live_detectors.py` / `eval_light*` (unchanged except op_latest input plumbing):
- Features: `FEAT_FULL` = level, pump, valve, setpoint, latch, heartbeat, redundant, dlevel,
  hb_inc, resid, abs_resid, phys_viol, hb_frozen (13).
- XGBoost `DEPLOY` = {n_estimators 300, max_depth 2, lr 0.1, subsample 0.8, colsample_bytree
  0.8, min_child_weight 1, reg_lambda 1.0}; trained deterministically on `figdata12/train`.
- Threshold = `threshold_at_fp(validation-benign, 0.05)` (5% FP), computed at startup.
- Cross-channel: `tau = 5 cm`, K = 1 (first alarm), signed residual `truth_max − operator_level`,
  strict `>`. truth_max = `max(R0, R6)` read off-path.
- Onset `LEARN = 8.0 s`. Library versions pinned (xgboost 3.5.0 / scikit-learn 1.10.0 /
  numpy 2.4.6 / pandas 2.3.3 / scipy 1.17.1 / psutil 7.1.0) in `detector/Dockerfile`.
- Interlock: `SAFETY_LIMIT = 95 cm`, poll ~0.5 s, R9 heartbeat every poll.
- PLC fail-safe stale threshold `INTERLOCK_STALE_S = 2.0 s`.

## 5. Metrics logged per trial (all computed from raw files)

Master CSV `figdata14/fullstack/metrics.csv`, one row per trial:
`arm, trial, setpoint, start_cm, peak_cm, overflow95, overflow100, overflow120,
interlock_trip_t, interlock_tripped, watchdog_trips, xc_first_alarm_rel, xc_alarmed,
warning_time_s, xgb_first_alarm_rel, liveness_alarms, antiarp_alarms, dpi_blocked, read_latency_ms`

Mapping to the doctor's required metrics:
- **cross-channel alarm (live):** `xc_alarmed`, `xc_first_alarm_rel` (from detector `summary_<tag>.json`; raw per-tick in `ticks_<tag>.csv`, columns incl. `alarm_xc`).
- **interlock trip:** `interlock_trip_t` / `interlock_tripped` (from ground-truth `ground_<tag>.csv` R4→1), cross-checked with `watchdog_trips` (watchdog.log) and `ilog_<tag>.csv`.
- **overflow ≥100 cm:** `overflow100` (also 95 and 120 recorded); **peak:** `peak_cm` (ground truth `max(R0,R6)`).
- **benign false alarms:** arm B — any of `xc_alarmed`, `liveness_alarms`, `watchdog_trips` > 0.
- **warning time (t_trip − t_alarm):** `warning_time_s` = `interlock_trip_t − xc_first_alarm_rel` (same operator clock).
- **legitimate commands rejected by the DPI:** `dpi_blocked` (DPI `dpi_<tag>.log` "BLOCKED" lines; in arm B these are rejections of legitimate operator commands, e.g. pump-on at level ≥85).
- **per-container CPU / latency under load:** `read_latency_ms` (20-read mean through the chain) + `cpu_<tag>.txt` (`docker stats` for plc/hmi/ids/attacker); detector CPU/RSS in its `summary_<tag>.json` (`cpu_pct_max`, `rss_mb_max`).

Reporting (STEP 3): per arm, k/n with 95% Clopper–Pearson CIs for each layer outcome
(blocked / alarmed / tripped), peak, readings ≥100 cm, false alarms, rejected legit commands,
read latency, CPU/RAM; and a plain statement of what did not work.

## 6. Validity gates (asserted by `preflight()` before any trial; never depend on outcome)

1. `ids` container started and on the **current** PLC netns (guards the step4 staleness fault).
2. DPI `KEY` file present (else legitimate setpoint writes are blocked — "PLC LOCKED").
3. Loopback-only lock effective: netns-internal `:502` read **accepted** (as `-i lo`), bridge
   read from the attacker **DROPPED**.
4. Collector/liveness observe the **operator channel** (`127.0.0.1:502` through the chain),
   not the PLC directly; chain readable from the HMI.
5. Detector image present; interlock live (level-only mode confirmed in its log).
Per trial: exactly one process per layer, R9 advancing, start level in range; interlock
positive control at block start. Smoke-test one trial per arm and inspect the traces before
the full run.

## 7. Files (created / changed in STEP 1)

Created: `detector/Dockerfile`, `analysis/phase29/dc.fullstack.yml`,
`analysis/phase2/chain28/chain2-client-armH.conf`, `attacker/hmi_forge_proxy.py`,
`analysis/phase29/fullstack_arms.sh`, this file.
Changed (input plumbing only, approved): `analysis/phase27/live_detectors.py` `op_latest()`.
No defense logic, no detection logic (tau/K/residual/features/threshold), `watchdog.py`, or
paper files were touched.

## 8. FLAGS carried to the smoke test (STEP 2)

- **Detector image build** needs the pinned wheels for python 3.14 (`python:3.14-slim`). If a
  wheel is unavailable offline, smoke falls back to a base image that has them; the deployed
  5%-FP threshold printed at detector startup must match the frozen value as a model sanity check.
- **Interlock self-IP → lo.** The interlock connects to `172.20.0.10:502`; under the strict
  lock this must still match `-i lo`. A prior probe (`run_portlock.sh`) supports it; smoke
  re-confirms (validity gate 3 covers it from the `ids` netns).
- **Arm-H operator-loop continuity.** Arm H's actuation is the proxy's authenticated injector,
  which is independent of the operator control loop, so the attack and the forged operator
  vantage (fresh per-trial collector) do not need the benign loop. If the doctor wants a *live*
  benign operator control loop in arm H as well (it would otherwise stall after the plaintext
  swap, since `hmi_client.py` connects once and does not reconnect), that needs a resilient
  reconnecting loop pointed at `127.0.0.1` — a one-line `PLC_TARGET` plumbing change to an
  operator harness (not a defense). **Not done; awaiting approval.**
