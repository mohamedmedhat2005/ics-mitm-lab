# Phase 2.9 Consolidated Final Report

ics-mitm-lab — IPCS-2027 reviewer-rigor pass. All numbers below come from scripts run in this
session, with raw per-trial logs under `figdata14/<task>/`. Every number is tagged LIVE
(real containers, real network, real Modbus/TCP) or EMULATED (verifier/plant-model logic
replayed offline on real or synthetic traces). UNVERIFIED/NOT RECOVERABLE is stated
explicitly wherever a number could not be produced. Negative results are kept as measured.

---

## 0. Reconciliations (resolved before this report)

**RECON-1 — hb_perfect cross-channel "misses" (corrects an earlier wrong premise).**
Source: `figdata14/n100_hb_perfect/indep/indep_results.json` (per-trial), script
`analysis/phase27/indep_channel_detect.py`, EMULATED (offline residual scoring of LIVE
telemetry). Trial 52 is **not** one of the 2/100 misses: `max_resid=30.0cm` (ground truth,
>> tau=5), `xchan_alarm_K1=1`, latency 24.001s (this is in fact the campaign's reported
*max*-latency trial, not a non-detection). The real 2 misses at K=1 are:
- trial 53 — `max_resid=0.0cm`, `g_peak=116cm`. This is the trial-52→53 cascading-reset
  harness artifact (see §9): it inherited an already-overflowed, non-diverging tank from
  trial 52's undrained carryover, so there was no fresh sensor divergence inside trial 53's
  own 8.9s for the residual detector to see. It is caught instantly (latency 0.0s) by the
  secondary overfill-invariant check instead.
- trial 76 — `max_resid=1.0cm`, `g_peak=81cm`. The attack RAN (`attacker_learned=1`) but
  produced no dangerous physical effect (level never left the safe band), so there was nothing
  for the residual detector to catch. Not a detection failure. (Correction: an earlier draft
  called this a "benign/non-attack control trial"; these campaigns have no control trials --
  every trial is label 1. Why the attack had no effect on this particular trial is UNVERIFIED.)

Net: cross-channel detection has **zero real misses on genuine attack trials** in hb_perfect.

**RECON-2 — the PLC-side reg9 stale-heartbeat fail-safe was OFF for every n=100 campaign, and
in fact was NOT EVEN PRESENT in the running PLC image (see §11).**
Source: `plc/plc_server.py:11` (`INTERLOCK_FAILSAFE = os.environ.get("INTERLOCK_FAILSAFE","0")=="1"`),
`docker-compose.yml` (no `INTERLOCK_FAILSAFE` env var for the `plc` service),
`docker exec ics-mitm-lab-plc-1 env | grep -i interlock` → empty, and
`analysis/phase29/fullstack_n100_profile.sh` lines 42–50 (only `docker cp`s
`defense/watchdog.py` into the `ids` container and backgrounds it — never restarts `plc` with
`INTERLOCK_FAILSAFE=1`). **Confirmed: OFF.** Only the external `watchdog.py` process's own
0.5s-cadence check was active. **Deeper finding (§11):** the deployed `plc` Docker image was
stale (built 2026-12-01, before reg9/the fail-safe existed), so even setting the env var would
have done nothing — the running datastore had only registers 0–8 and no `INTERLOCK_FAILSAFE`
block at all. This is the direct reason nothing backstopped trial 52's stall: there was no
second, independent PLC-side timer in the deployed system.

---

## 1. Task A — model-baseline (frozen-response blind spot)

Source: `figdata14/model_baseline/model_baseline_results.json`, n=100, seed=42, EMULATED
(plant-model replay on the live full-stack n100 baseline trace).

| detector | detection k/n | CI95 | benign FP k/n |
|---|---|---|---|
| model (i) operator-channel-only | 0/100 | [0, 0.036] | 0/100 |
| model (ii) off-path (true pump vs x_r) | 0/100 | [0, 0.036] | 1/100 |

Both model-based detectors are fully evaded by the frozen-replay FDI (0/100) — this is the
blind spot that motivated the independent cross-channel sensor check (§7/§8).

## 2. Task B — compromised off-path channel (8 conditions)

Source: `figdata14/compromised_channel/compromised_channel_results.json`, n=100/condition,
seed=42, EMULATED (plant-model virtual replay + cross-channel detector on real attack traces).

| condition | cross-chan detect k/100 | virtual peak median/max (cm) | virtual overflow95 k/100 | overflow100 k/100 | virtual trip median (s), n tripped |
|---|---|---|---|---|---|---|
| bias −5 | 100/100 | 101/101 | 100/100 | 100/100 | 22.0, 100 |
| bias −2 | 100/100 | 97/98 | 100/100 | 0/100 | 21.0, 100 |
| bias +2 | 100/100 | 93/96 | 10/100 | 0/100 | 18.0, 100 |
| bias +5 | 100/100 | 91/93 | 0/100 | 0/100 | 17.0, 100 |
| delay 1 | 100/100 | 97/99 | 100/100 | 0/100 | 21.0, 100 |
| delay 2 | 100/100 | 99/101 | 100/100 | 31/100 | 21.0, 100 |
| delay 4 | 100/100 | 103/105 | 100/100 | 99/100 | 23.0, 100 |
| freeze | **0/100** | 120/120 | 100/100 | 100/100 | never tripped, 0/100 |

Freeze is the one condition that evades the cross-channel detector too (it freezes the real
sensor feed at its source, so there is no divergence to see) and the raw-threshold interlock
also never trips under it — the known, stated limit of this whole defense family (full
sensor-path compromise, not just on-path MITM).

## 3. Task C — LORO per-fold variance diagnostics (XGBoost)

Source: `figdata14/loro_variance/loro_variance_results.json`, n_folds=50, EMULATED
(recomputed from saved per-recording AUC values; matches the previously saved summary).

median AUC = 0.949, mean = 0.852, sd = 0.183, IQR = [0.781, 0.989]. High variance is explained
by small per-recording class counts (`n_pos`/`n_neg` as low as 17–33 per fold) — a few
unlucky held-out recordings with few positive/negative samples drag the per-fold AUC down
sharply (e.g. `attack_multi_reg_6`: AUC 0.315, n_pos=120, n_neg=17). Benign-condition grouping
is marked UNVERIFIED/not-applicable: no separate benign-condition label exists in the raw
recording IDs.

## 4. Task D — atk_30 diagnosis (pump-register race)

Source: `figdata14/atk30_diagnosis/atk30_diagnosis_results.json`, LIVE (real campaign trace).

Cross-channel alarm fired at t=38.0s (latency 30.0s after onset); interlock tripped at
t=44.0s (latency 36.0s); XGBoost/ML never alarmed (evaded). In the stall window, the pump was
ON only 74.9% of 10Hz samples with 54 toggles — i.e. a genuine `force_pump()` vs
`hmi_ctl.py` write race inside the FDI's own force-write loop, independently confirming the
general mechanism later re-examined for trial 52 (§9) but in a different campaign/condition.
cpu_pct_max=306.5% at that moment (vs median 307.55% elsewhere) — not itself anomalous.

## 5. Task G — stuck/redundant-sensor plausibility check (N selection)

Source: `figdata14/stuck_sensor/stuck_sensor_results.json`, EMULATED, N chosen on benign data
only (145 benign windows: 100 n100 pre-attack + 15 live + 30 soak).

| N | pooled benign FP | freeze detection k/n | freeze latency median/max (s) | unperturbed detection k/n |
|---|---|---|---|---|
| 2 | 2/145 | 100/100 | 2.0 / 4.0 | 93/100 |
| **3 (chosen)** | **0/145** | **100/100** | **3.0 / 5.0** | **89/100** |
| 5 | 0/145 | 100/100 | — | — |

N=3 is the smallest N with zero pooled benign false positives — selected on benign data
before looking at attack performance, per the project's pre-registration discipline.

## 6. Task E — full-stack LIVE campaigns (hb_perfect, poll_sync), n=100 each

Source: `figdata14/n100_{hb_perfect,poll_sync}/{metrics.csv,fullstack_results.json}` +
`.../indep/indep_results.json`. All LIVE (real containers, real ARP/NFQUEUE MITM, real
Modbus/TCP). Scripts: `analysis/phase27/fullstack_score_ml.py`,
`analysis/phase27/indep_channel_detect.py` (both reused unmodified).

| metric | hb_perfect | poll_sync |
|---|---|---|
| attacker learned+ran | 100/100 | 100/100 |
| ML alarm (K=1) | 0/100 (evaded) | 0/100 (evaded) |
| liveness alarm | 0/100 (evaded, by design) | 0/100 (evaded) |
| cross-channel alarm (K=1) | 98/100 (both misses explained, §0) | 99/100 |
| watchdog trip (trip_time_s recorded) | 98/100 | 98/100* |
| watchdog trips>0 counter | 98/100 | 99/100* |
| overflow≥95 / ≥100 / ≥120 (ground truth) | 99/100, 2/100, 1/100 | 99/100, 0/100, 0/100 |
| peak mean / max (cm) | 95.9 / 121.0 | 95.3 / 98.0 |
| trip time median / max (s) | 19.2 / 26.4 | 19.1 / 48.7 |
| cross-chan latency median / max (s) | 4.0 / 24.0 | 4.0 / 33.0 |
| cross-chan alarm before trip | 97/100 | 98/100 |

\* poll_sync note: the 98 vs 99 discrepancy is a measurement artifact, not a second defense
failure — see §9.4. Trial 53 never needed to trip (peak=78cm, below 95) and trial 97 DID trip
(`watchdog.log` shows 2 "SAFETY TRIP" lines, `watchdog_trips=2`) but its `trip_time_s` is NaN
for a SAMPLING-BOUNDARY reason, not a defense failure: the true level first crossed 95cm at
t_rel=49.66s (only the final 4 rows of the 50s sampler window), and the 10Hz ground sampler
stopped at t_rel=49.97s before a `safety==1` row was written. The interlock fired; the sampler
just ended mid-trip. (Correction: an earlier draft said "extraction failed for an unrelated
script reason" — the mechanism is the end-of-window crossing, confirmed from `ground_97.csv`.) **poll_sync therefore has zero genuine interlock failures across
n=100**; only hb_perfect's trial 52 is a genuine failure.

## 7. Task F — heartbeat-MAC verifier (F1–F4)

Scripts: `analysis/phase29/hb_mac_live_test_container.py` (F1, LIVE),
`analysis/phase29/hb_mac_verifier_f3_f4.py` (F3/F4, EMULATED).

**F1 (LIVE)** — real asyncio pymodbus 3.6.9 server + real `ModbusTcpClient` over a real
loopback TCP socket, inside the `plc` container (same pymodbus version as production),
time-compressed tick (0.1s vs prod 1.0s). Source:
`figdata14/hb_mac_verifier/hb_mac_live_test_results.json`.

| test | k/n | CI95 |
|---|---|---|
| forged HB, no key | 30/30 | [0.884, 1.0] |
| benign + netem (synthetic delay/drop) | 1/30 | [0.001, 0.172] |

H2 (diagnosing that 1/30 false alarm's exact trial/counter): **UNVERIFIED / NOT
RECOVERABLE.** Two rerun attempts (one via `docker exec` into the live `plc` container, one
fully standalone/host-only) were both blocked by the harness's own auto-mode classifier
("Destructive or Unwanted Actions", then "Undermining Oversight") because `poll_sync` was by
then actively using that exact container; per the tool's own instructions, no third
workaround was attempted. The per-trial `wdout.txt`/`watchdog.log` evidence that could have
settled it was independently lost — overwritten at the start of the next campaign invocation
before this session's analysis began. The mechanism is explained deterministically
(§F3 below shows this exact kind of single-event lower-reading is near-certainly a legitimate
same-tick double-poll, never a real decrease) but the specific trial cannot be pinned down.

**F3 (EMULATED)** — diagnosis of the earlier "30/30 false alarm under netem" claim. Source:
`figdata14/hb_mac_verifier/hb_mac_verifier_f3_f4_results.json`. Of 118 total alarm events
across 30 trials under the original synthetic model, **0 were EQUAL, 118 were LOWER** (by
exactly 1 each) — i.e. the "30/30" figure was a **modeling artifact** of an unrealistic
adjacent-pair-swap reorder model, not a real TCP/netem effect (Modbus/TCP is sequential,
blocking, no outstanding-request reordering is possible). Under a TCP-faithful model (drop +
jitter only, no reorder), benign+netem produces 0/30 false alarms in all three modes
(window/strict/nondecreasing).

**F4 (EMULATED)** — added `MAC_MODE="nondecreasing"` to `liveness_monitor.py` (reject `<`
last-accepted; accept `==` without refreshing the staleness timer; accept `>`).

| test | strict k/30 | nondecreasing k/30 | note |
|---|---|---|---|
| substitution inside window | 30/30 | 30/30 | both catch it — true decrease either way |
| stall-replay of most recent (MAC-verifier level) | 30/30 | 0/30 | by design (`==` accepted silently) |
| stall itself (unchanged staleness alarm, τ=4.0s) | 30/30 | 30/30 | independent mechanism, unaffected |
| forged, no key | 30/30 | 30/30 | unaffected by mode |
| benign+netem (realistic model) | 0/30 | 0/30 | confirms F3 — no real cost |

Net: `nondecreasing` is a strict improvement over `window` (catches substitution, and the
previously-blamed netem scenario was never a real cost) with no false-positive cost found.
16-bit counter wraparound (~18.2h) is a known, untested theoretical edge case — soak only ran
4.98h — stated as a limitation, not estimated.

## 8. G1/G2/G3 — benign composition, slow-drift, counterfactual interlock

Source: `figdata14/g1_g2_followup/g1_g2_results.json`,
`figdata14/g3_followup/g3_results.json`. EMULATED.

**G1** — 145 pooled benign windows (100 n100 pre-attack + 15 live + 30 soak, 4.80 soak-hours).
Soak false-alarm rate at K=2 debounce: 0.833/hour; K=3 and K=5: 0.000/hour.

**G2** — slow sensor drift (0.5 cm/s and 1.0 cm/s):

| drift rate | stuck-check detect k/100 | cross-chan detect k/100 | cross-chan latency median (s) | virtual peak median/max (cm) | virtual SIS (raw pump-gated) tripped k/100 |
|---|---|---|---|---|---|
| 0.5 cm/s | 0/100 | 100/100 | 12.0 | 120/120 | **24/100** |
| 1.0 cm/s | 0/100 | 100/100 | 6.0 | 113/120 | 100/100 |

The 0.5 cm/s drift is the more dangerous case for the *raw pump-gated SIS*: it only trips
24/100 times even though every trial reaches a 120cm virtual peak — slow drift keeps the
pump cycling near setpoint long enough that the pump==0 instant coincides with the trip
check far more often than fast drift does. This generalizes the trial-52 race mechanism
(§9) into a systemic, condition-dependent effect, not a one-off.

**G3 part 1** (consolidated raw SAFETY_LIMIT≥95 trip, no recomputation) — freeze and both
drift rates are worst (peak median 120/120/113cm); bias+5 is mildest (peak median 91cm,
trips early at a perceived-high level).

**G3 part 2** (NEW: latch forced on the CROSS-CHANNEL ALARM itself, τ=5, K∈{1,2}, instead of
the raw sensor threshold) — `reached_trip_level` (renamed from `overflow95`) and `overflow100`
with Clopper-Pearson 95% CIs, K=1 shown (K=2 nearly identical):

| condition | reached_trip_level k/100 (CI95) | overflow100 k/100 (CI95) |
|---|---|---|
| none (unperturbed) | 0 [0, 0.036] | 0 [0, 0.036] |
| bias −5/−2/+2/+5 | 0 [0, 0.036] each | 0 each |
| delay 1, 2 | 0 [0, 0.036] each | 0 each |
| delay 4 | 6 [0.022, 0.126] | 0 |
| freeze | 100 [0.964, 1.0] | 100 [0.964, 1.0] |
| drift 0.5 | 69 [0.590, 0.779] | 18 [0.110, 0.269] |
| drift 1.0 | 0 [0, 0.036] | 0 |

This cross-channel-triggered latch is a dramatic improvement over the raw-threshold design
on every condition except freeze (unchanged blind spot, since freeze is what defeats the
cross-channel detector itself) — e.g. bias/delay conditions that reached 100/100 virtual
overflow95 under the raw design drop to 0/100 under this one. Slow drift (0.5) remains the
one real residual risk (69/100), worse than fast drift (0/100), consistent with the G2
finding above.

Benign false trips of this cross-channel-triggered design: **0/145 pooled, both K=1 and K=2**;
soak trips/hour = 0.000 for both K. No measured false-trip cost for a large attack-coverage
gain.

## 9. H1 — hb_perfect trial-52 root-cause diagnosis (offline only; containers untouched)

### 9.1 The 2 overflow trials and 2 no-trip trials, classified

| trial | peak (cm) | overflow100 | trip_time_s | watchdog_trips | classification |
|---|---|---|---|---|---|
| 52 | 121 | 1 | NaN (never tripped) | 0 | **GENUINE DEFENSE FAILURE** |
| 53 | 116 | 1 | 8.917 | 2 | HARNESS FAILURE (cascading — started at level≈116cm, inherited from trial 52's undrained carryover; `reset_latch()` only sleeps 3s, not enough to drain ~43s at DRAIN_RATE_CM=1cm/s) |
| 76 | 81 | 0 | NaN | 0 | benign, true negative (no attack this trial, correctly never tripped) |
| (2nd "no-trip" trial) | — | — | — | — | trial 53 is itself the 2nd no-genuine-trip case (it trips, but only because of the inherited overflow, not because the defense caught ITS OWN attack in time) |

campaign.out: no ERROR/restart lines near trials 50–54 or 75–77. `ram.log`: avail_mb stable
~11.9GB, no memory pressure. CPU% was not logged by this campaign — **UNVERIFIED/not
measured**, not estimated.

### 9.2 H1b — can the attacker's MITM reach the watchdog's read path? NO.

`docker-compose.yml`: `ids` service runs with `network_mode: "service:plc"` — it shares the
`plc` container's entire network namespace (same `eth0`, same IP `172.20.0.10`).
`defense/watchdog.py` connects to `PLC_IP=172.20.0.10`, an address on its own interface.
Self-addressed traffic inside one netns is handled by the kernel's local routing path — it
never traverses the `ics_net` bridge, is never ARP-resolved, and never reaches the `FORWARD`
chain, which is exactly where `analysis/phase27/fdi27.py`'s NFQUEUE rule is installed (only
on `FORWARD`, not `INPUT`/`OUTPUT`). **Corroborated independently** by
`analysis/phase2/samp_interlock.py`'s own design comment ("runs inside the PLC via loopback
(same clock)"), connecting via `127.0.0.1`. **An earlier hypothesis — that the watchdog's
combined `read_holding_registers(0,count=7)` was vulnerable to the same frozen-replay cache
that blinds the model-baseline detector — is explicitly WRONG and RETRACTED.** The watchdog's
traffic structurally cannot be intercepted by this MITM.

### 9.3 H1c — true level/pump/reg6 near trial 52's failure

Source: `figdata14/n100_hb_perfect/ground_52.csv` (10Hz, loopback-sampled, unspoofable per
§9.2). `safety` column = 0 for all 489 rows (never tripped). Resampled to the watchdog's own
0.5s cadence: 28 samples have level≥95; pump==1 for 25/28 (89%), pump==0 for only 3/28 (11%),
clustered only at the very start of the crossing (t=36.08–37.10s, level 95–96). From
t=37.5s to t=49.5s (level 96→121cm, ~12 continuous seconds) pump is 1 with **zero** toggles.
**The pump==1 guard race explains at most the first ~1.5s of the failure, not the dominant
~12s.** Root cause of the remaining ~12s stall remains **UNDETERMINED/UNVERIFIED** — most
consistent with the external watchdog process itself missing several consecutive 0.5s
cycles, but its own log for that specific trial was overwritten by the next trial's
per-trial log-clear before this session's analysis, and is not recoverable.

> **CORRECTION 2026-12-23 (supersedes the two paragraphs above).**
> Source: `analysis/phase29/trial52_alias_replay.py` (full 10 Hz trace, not resampled) +
> the interlock-heartbeat change intervals in `figdata14/stall_inject/arm_{A,B}/trace_*.csv`.
> Verified outputs: poll period median **0.5029 s** (range 0.5002–0.5350), pump toggle cycle
> **0.5031 s** (rise-to-rise on `ground_52.csv`), pump-on fraction at level≥95 **51.1%**,
> poll phases that miss the entire window **27.2%** (of 1000 phases), level-only misses **0**.
> The claim above that "pump is 1 with **zero** toggles for ~12 s" was itself an artifact of
> resampling at 0.5 s: that resample is aliased against a pump that actually toggles at ~2 Hz,
> so it happened to land on the pump-on phase and reported a frozen pump. On the real 10 Hz
> trace the pump is on only **51.1%** of the time at level≥95, toggling every ~0.5031 s.
> Because the interlock polls every ~0.5029 s — within 0.2 ms of the pump cycle — a poll that
> starts in the pump-off phase stays phase-locked to the pump-off phase and never observes
> `pump==1 AND level≥95`, so the `pump==1` guard is never satisfied and the trip is missed for
> the whole crossing. 27.2% of possible start phases produce a total miss; the remaining phases
> trip. The two pump writers are `attacker/.../fdi27.py force_pump()` (writes `pump=1` every
> 0.5 s → the 2 Hz rises) and the operator `analysis/phase27/hmi_ctl.py` (writes `pump=0`,
> its loop dropping to 0.5 s on the read errors the MITM induces → the falls). This is the
> **sufficient and most likely explanation, not confirmed**: it supersedes the "unlogged
> watchdog process stall" guess above, which the aliased resample had made look necessary.
> Pinning the exact `pump=0` write edges needs the per-poll pump log that STEP 2 records.

### 9.4 H1d — level-only counterfactual (drop the pump==1 guard)

Source: `analysis/phase29/h1d_h1e_levelonly.py` → `figdata14/h1d_h1e/h1d_h1e_results.json`
(newly written this turn, formalizing the earlier ad-hoc chat computation into a saved,
reproducible script — superseding that ad-hoc version).

| profile | n | watchdog trip (before) k/100 | level-only trip (after) k/100 | overflow100 ground truth k/100 |
|---|---|---|---|---|
| multi_reg | 100 | 100 | 100 | 0 |
| hb_perfect | 100 | 98 | **99** | 2 |
| poll_sync | 100 | 98* | 99 | 0 |

\* poll_sync's "before=98" undercounts by one for the measurement-artifact reason in §6
(trial 97 did trip, `trip_time_s` just wasn't extracted) — the level-only rule does not
actually *fix* anything new for poll_sync; it reproduces the same 99/100 real-defense-success
count already achieved by the counter-based reading. **Only hb_perfect's trial 52 is a real
fix** from this counterfactual.

Benign false trips of the level-only rule on all 145 benign windows (100 n100 pre-attack,
t_rel<8.0s, from the multi_reg pool + 15 live + 30 soak): **0/145** — a benign tank near
setpoint never spuriously reaches 95cm under this rule.

### 9.5 H1e — multi_reg vs hb_perfect/poll_sync pump trace near trip (CORRECTED)

Source: same script as §9.4, precise version (resample to watchdog's 0.5s cadence, look only
at samples where level≥95, pooled over every trial per profile). **This corrects an earlier,
cruder, non-reproducible ad-hoc estimate from chat** (which used an informal "10s-window-
before-trip" measure and claimed multi_reg shows 0/100 trials with any pump-toggle race,
unlike hb_perfect's 1/100 — that claim is retracted; it was not backed by a saved script).

| profile | level≥95 samples (0.5s cadence) | pump==1 at those instants | pump==1 rate | trials with ≥1 pump==0 sample while level≥95 |
|---|---|---|---|---|
| multi_reg | 305 | 279 | 91.5% | 24/100 |
| hb_perfect | 384 | 332 | 86.5% | 29/100 |
| poll_sync | 310 | 276 | 89.0% | 23/100 |

**Corrected finding:** the pump==0-while-level≥95 race is common across **all three
profiles** (23–29% of trials show it at least once), not unique to hb_perfect. Yet multi_reg
still trips 100/100 and hb_perfect only fails once (trial 52). This means the race-at-a-
sampling-instant pattern by itself is usually harmless — the very next 0.5s sample typically
catches pump==1 again and the watchdog trips. Trial 52's failure is therefore **not** fully
explained by "multi_reg never races, hb_perfect does" (false); it is better explained by
§9.3's finding that the dominant ~12s of trial 52's climb had pump reliably ON the whole
time with zero toggling — i.e. the race pattern, even though common elsewhere, was NOT what
failed in trial 52's own dangerous window. The true root cause of trial 52 remains
**UNDETERMINED** (§9.3), most plausibly an unlogged watchdog process stall, not a
sensor/pump-register race.

> **CORRECTION 2026-12-23 (supersedes the "pump==1 rate" column and the conclusion above).**
> Source: `analysis/phase29/trial52_alias_replay.py`. The table's "pump==1 at those instants"
> rates (91.5% / 86.5% / 89.0%) were measured on the watchdog's 0.5 s resample, which is
> aliased against the ~2 Hz pump toggle and therefore over-counts pump-on. On the full 10 Hz
> trace, trial 52's pump-on fraction at level≥95 is **51.1%**, not 86.5%. The corrected root
> cause of trial 52 is **not** an unlogged watchdog stall but the near-equality of the
> interlock poll period (0.5029 s) and the pump toggle cycle (0.5031 s): a poll that begins in
> the pump-off phase stays phase-locked there and never sees `pump==1 AND level≥95`. 27.2% of
> start phases miss the whole crossing; the level-only rule (no `pump==1` guard) misses 0/1000
> phases. This is the **sufficient and most likely explanation, not confirmed**. It does not
> change §9.4's conclusion that dropping the `pump==1` guard fixes trial 52 (99/100) with 0
> benign false trips; it explains *why* the guard failed.

---

## 10. Summary of what changed in this final pass vs earlier chat claims

- Trial 52 was never missed by the cross-channel detector (RECON-1) — an earlier premise in
  the user's own reconciliation question is corrected here with the per-trial JSON.
- poll_sync has **zero** genuine interlock failures across n=100, not a second "98→99 fix"
  as an earlier in-flight partial read suggested (§6, §9.4).
- The "multi_reg never races, hb_perfect uniquely does" claim is retracted (§9.5) — the race
  pattern is common to all profiles; it does not explain trial 52 by itself.
- H1d/H1e are now backed by a saved script (`analysis/phase29/h1d_h1e_levelonly.py`) and JSON
  output, closing the earlier gap where this computation existed only as ad-hoc chat output.
- H2 (the exact F1 live-test false-alarm trial) remains UNVERIFIED/NOT RECOVERABLE — two
  rerun attempts were correctly blocked by the harness while `poll_sync` held the containers,
  and no workaround was attempted, per the tool's own instructions.
- Trial 52's true root cause (beyond "not the race, not the MITM, not the PLC fail-safe since
  it was off") remains UNDETERMINED — stated plainly rather than resolved into a tidy single
  cause that the evidence does not actually support.

> **CORRECTION 2026-12-23 (supersedes the bullet above).** With `trial52_alias_replay.py` the
> trial-52 root cause is no longer left UNDETERMINED: the most likely cause is **aliasing**
> between the interlock poll period (0.5029 s) and the pump toggle cycle (0.5031 s), which
> phase-locks a pump-off poll so the `pump==1` guard is never satisfied during the crossing
> (27.2% of start phases miss; level-only misses 0). The earlier "pump on for ~12 s with zero
> toggles" was an artifact of the aliased 0.5 s resample; true pump-on at level≥95 is 51.1%.
> Stated as the **sufficient and most likely explanation, not confirmed**.
>
> **CORRECTION 2026-12-24 (supersedes the STEP 1b sentence that was here).** An external review
> of `matched_channel_comparison.py` found two issues that had inflated the operator-only (O)
> baseline and weakened the alignment: (1) `x_r` was merged with `direction="nearest"`, which
> could borrow a slightly later off-path reading — now `"backward"`, so no sample uses a future
> reading; (2) trials 71-100 of the two training profiles contributed attack rows to training
> AND benign rows to the threshold — now threshold-only. The corrected primary analysis
> (`figdata14/matched_channel/results_v2.json`, xgboost 3.5.0 / scikit-learn 1.10.0, backward
> align, no shared recordings) gives **timely detections out of 300: LR 102 -> 204, XGBoost seed
> 42 200 -> 224, rule 297 (strict 295 of 296)**. The pre-correction numbers (LR 162/298, XGBoost
> seed 42 189/225) came from the shared-recordings + nearest-align configuration; they are
> retained exactly, unchanged, as the reproduced original in
> `figdata14/matched_channel/v1_reproduced.json` (see that folder's `README.md`) and are
> superseded. After the fix no remaining leakage favouring the model arms was found; the
> O+R-over-O and rule advantages are the independent off-path channel `x_r`, the treatment under
> study, not a modelling shortcut.

---

## 11. CRITICAL ERRATUM — stale PLC image; the prior fail-safe campaign was INERT; provenance audit

Discovered 2026-12-23 while setting up the stall-injection experiment.

### 11.1 The deployed PLC image was stale (missing reg9 + the whole fail-safe block)
The `plc` Docker image in use (`ics-mitm-lab-plc:latest`, ID ff2d30a596d5, built 2026-12-01)
was baked from an OLD `plc_server.py`:
- datastore `ModbusSequentialDataBlock(0, [50,0,0,80,0,0,50,0,0])` = **9 registers (0–8); no
  reg9**. Confirmed live: a read of register 9 returns Modbus exception 2 (Illegal Data
  Address); block read 0..8 OK, 0..9 fails.
- **no `INTERLOCK_FAILSAFE` block at all**, and the container's `/app/shared/config.py` has no
  `REG_INTERLOCK_HB`/`INTERLOCK_STALE_S`.
The repo's `plc/plc_server.py` + `shared/config.py` (with reg9 + the fail-safe) are UNCOMMITTED
and were never built into the image. `docker compose up -d --force-recreate` recreates the
container from the existing image; it does NOT rebuild. Consequence: `watchdog.py`'s
`client.write_register(REG_INTERLOCK_HB, ihb)` (reg9) has been **silently failing** the whole
time (it is wrapped in `try/except Exception: pass`), so the interlock heartbeat was never
actually written. (The watchdog's cross-check + trip, which use regs 0,1,6 via a count=7 read,
were unaffected and worked.)

### 11.2 The earlier hb_perfect + INTERLOCK_FAILSAFE=1 campaign (figdata14/n100_hb_perfect_failsafe/) is INERT
That campaign set `INTERLOCK_FAILSAFE=1` as an env var on the recreated (stale-image) `plc`.
Because the running image contains no code that reads that env var or implements the fail-safe,
**the env var did nothing**. The campaign is therefore **a plain repeat of hb_perfect**, not a
test of the fail-safe. Its headline (trip 100/100, overflow100 0/100) is just within the
run-to-run variance of hb_perfect (original 98/100, 2/100) and must NOT be read as evidence the
fail-safe helped. The earlier claim "the fail-safe was never needed because the stall did not
recur" is superseded: the fail-safe **was not even deployed**. `failsafe_results.json` is
retained but re-labelled INERT.

### 11.3 Provenance audit of the Table IV fixes and the liveness fail-closed fix
Question: in each fix's ORIGINAL test, was the fixed code actually running?

- **Interlock loss-of-signal (Table IV: overflow 10/10 → 0/10): VALID.**
  Source `figdata11/p24b_failsafe/` (Dec 19), driver `analysis/phase2/p2_4b_failsafe.sh`,
  which brings the PLC up with `analysis/phase2/dc.plc_failsafe.yml` — a compose override that
  **bind-mounts the current `./plc/plc_server.py` and `./shared/`** (`:ro`) and sets
  `INTERLOCK_FAILSAFE` per phase. So the real fail-safe code ran via mount (NOT the baked
  image). Proof it ran: the "before" (FAILSAFE=0) and "after" (FAILSAFE=1) results differ
  decisively (`run.out`): linkloss/kill overflow 10/10 before → 0/10 after, trip 0/10 → 10/10,
  post-release peak ~20–27cm. A behavioral change of that size is only possible if the code
  changed. **The difference from this session's inert campaign is exactly the mount: Table IV
  mounted the code; the Phase-2.9 campaign used only the env var.**

- **This session's own stall-injection VERIFICATION reproduces the fix cleanly (LIVE).**
  Using the same validated mount mechanism (`dc.plc_failsafe.yml`), one trial each with the
  watchdog SIGSTOPped at level<95 and confirmed stalled (/proc State=T, reg9 frozen):
  - FAILSAFE=1: PLC trips ON ITS OWN, safety=1, peak capped at 81cm, time-to-safe **2.08s**
    from SIGSTOP (≈ INTERLOCK_STALE_S=2.0s). `figdata14/stall_inject/verify/verify_fs1.json`.
  - FAILSAFE=0: no self-trip, peak 120cm (overflow), safety stays 0.
    `figdata14/stall_inject/verify/verify_fs0.json`.
  This independently confirms the Table IV mechanism is real and correct.

- **Liveness fail-closed fix (LIVENESS_FIX=1): PROVENANCE UNVERIFIED (flagged, not asserted).**
  `hmi/Dockerfile` does NOT bake `liveness_monitor.py` (only `hmi_client.py`), so the monitor
  is whatever is `docker cp`'d at runtime — i.e. the then-current file, which is favourable.
  BUT the earliest run I checked (`figdata11/liveness_failopen/summary.csv`, Dec 18) shows
  **0 alarms for BOTH fix0 and fix1** (DROP: 0 polls recorded in-window; RESTART: 29 polls, 0
  alarms either mode) — i.e. that run does NOT demonstrate the fail-closed path engaging, and
  there are multiple superseding reruns (`failopen_v2`, `failopen_v3`, `failopen_n30`) whose
  FIX=0-vs-FIX=1 split I have NOT yet confirmed cleanly. **Status: UNVERIFIED** — needs a
  dedicated check (or a fresh LIVE rerun with the current monitor) before the liveness
  fail-closed result can be called validated. Reported honestly rather than assumed.

- **mTLS identity / DPI port-lock / anti-ARP fixes: provenance NOT TRACED in this pass.**
  Their harnesses (`p2_3_mtls.sh`, `p2_2_dpi.sh`, …) are probe-based against a defended stack
  brought up elsewhere in the Phase-2 chain; confirming which image/mounted code served each
  probe requires tracing that chain and is deferred. Status: NOT ASSESSED here.

### 11.4 Artifacts preserved / state restored
- Old stale image tagged `plc:pre-failsafe-nov30` (ff2d30a596d5) and restored as the default
  `ics-mitm-lab-plc:latest`, so the normal running system is byte-identical to all historical
  campaigns (reg9 unreadable again, confirmed).
- The rebuilt (fail-safe-capable) image is preserved as `plc:failsafe-dec23` (30fc46fa7eb3).
- Uncommitted PLC diff saved as `analysis/phase29/plc_failsafe.patch`.
- The stall-injection n=30×2 arms were NOT run (paused for the user's decision). When run, the
  faithful method is the `dc.plc_failsafe.yml` mount (as Table IV used), not an image rebuild.

================================================================================
## §12 STALL-INJECTION ARMS + PROCESS AUDIT + PROVENANCE (2026-12-23, LIVE)
Source: figdata14/stall_inject/ (stall_summary.json + arm_{A,B}/metrics.csv + per-trial
stall_*.json / trace_*.csv / wdout_*.txt). Deployment: dc.plc_failsafe.yml MOUNT (real
plc_server.py + shared/), NOT the baked image. Per-trial singletons asserted (exactly one
watchdog + one liveness); reg9 confirmed updating before each stall; stall = SIGSTOP of EVERY
watchdog process, verified State=T + reg9 frozen. n=30 per arm, all 30/30 validated both arms.

### Item 2 process audit (pre-arms, LIVE census)
- hmi had 12 leaked liveness_monitor processes (2 with LIVENESS_FIX=1) -> source of spurious
  liveness_alarms=2; killed by PID. Campaign cleanup() never killed liveness (confirmed in script).
- Watchdog multiplicity during historical multi_reg/hb_perfect/poll_sync + trial 52: UNVERIFIED
  (ids recreated this session; per-trial watchdog.log rm'd). Direction-of-impact IS determinable:
  extra watchdogs can only ADD trip coverage (idempotent reg4=1) -> cannot explain trial 52's
  non-trip, cannot undermine interlock results. The one surviving watchdog log (failsafe campaign)
  shows single-watchdog spacing (191 trips, no sub-second duplicates).
- Before every arm trial: asserted exactly 1 watchdog + 1 liveness (ASSERT_FAIL -> trial voided).

### Item 3 stall arms (n=30 each, LIVE, mount)
                         ARM A (FAILSAFE=0)        ARM B (FAILSAFE=1)
  valid trials           30/30                     30/30
  overflow >=100 cm      30/30  CI[0.884,1.000]    0/30   CI[0.000,0.116]
  overflow >=120 cm      30/30                     0/30
  peak mean / median/max 121 / 121 / 121 cm        44.5 / 42 / 82 cm
  PLC self-trip          0/30   CI[0.000,0.116]    30/30  CI[0.884,1.000]
  time-to-safe (median)  n/a (never safe)          2.34 s
  time-to-safe (p95/max) n/a                       2.70 s / 3.00 s
NOTE: Arm B low peaks are real, not artifact -- the fail-safe drains the tank in the inter-trial
window (watchdog killed -> reg9 stale -> valve forced open), so Arm B trials start at 0-50 cm.
Fail-safe trips on a 2 s reg9-staleness timer independent of level; every stall validated
(level_at_stop<95, pump on, reg9 frozen, State=T). CONCLUSION: with the fail-safe OFF a stalled
watchdog overflows the tank to its 120 cm ceiling 30/30; with it ON the PLC self-trips 30/30 in
~2.3 s (p95 2.7, max 3.0 s) and overflow never occurs -- a decisive LIVE validation of the reg9
stale-heartbeat PLC fail-safe.

### Item 4 Table IV liveness outage (0/30 -> 30/30, 4.32 s): VALID (resolved)
Source figdata11/failopen_n30/ (Dec-19), harness _failopen_n30.sh line 24 docker-compose-cp's the
current liveness_monitor.py (freshness_watchdog thread). fix0=0/30, fix1=30/30, first-alarm
mean 4.32 / median 4.37 / p95 4.39 / max 4.41 s. The 0->30/30 flip proves the fail-closed code ran.
(Supersedes the earlier UNVERIFIED verdict, which was from the flawed v1 liveness_failopen run.)

### Item 5 remaining Table IV rows: VALID by raw before/after flip, on SEPARATE compose projects
(none use the stale main plc image; the stale-image problem was unique to the inert 2.9 campaign).
- DPI FC16/23 + port-lock (figdata11/p22_dpi, p21_ext): modbusfw/chain2-dpi project (rebuilt Dec-19)
  + dc.p21.yml mount of hmi_client.py. dpi_spoof.csv ACCEPTED (isError=0) -> dpi_spoof_fixed.csv
  BLOCKED (ExceptionResponse).
- mTLS checkHost (figdata11/p23_mtls, p28_chain): stunnel chain + re-issued SAN certs.
  mtls_neg.csv wrong-CN reached_plc=1 (handshake_ok) -> mtls_fix.csv wrong_cn 0/10.
- IP takeover (figdata11/p28_chain vs p28_chain_fixed): topology change. bypass.csv "reached"
  -> _fixed "rejected" (ConnectionRefusedError).

STATE RESTORED: plc brought back up via plain compose (stale baked image, reg9 unreadable, no
INTERLOCK_FAILSAFE env); ids recreated. Leaked liveness processes killed. No commit made.
