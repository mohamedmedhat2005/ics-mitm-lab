# PREREG -- n=100 adaptive campaign, ATTACK_TYPE=hb_perfect, PLC-side fail-safe ENABLED

Pre-registered BEFORE running, per the user's request to close out the trial-52 interlock
failure (H1, Phase 2.9). Written 2026-12-22.

## Configuration
- Identical to the campaign that produced the original `figdata14/n100_hb_perfect/` trial 52
  (`analysis/phase29/fullstack_n100_profile.sh hb_perfect 100 45`): same containers
  (plc, hmi, attacker, ids), same attack profile (hb_perfect), same layers active, same
  defenses live (liveness monitor LIVENESS_FIX=0, interlock watchdog), same LEARN=8s,
  DUR=45s, setpoint ~ Uniform(60,80) per trial, n=100 trials, same random module state (not
  seeded in the original either -- `rand()` uses `$RANDOM`, so exact per-trial setpoints will
  differ, as they already do between hb_perfect and poll_sync; this is consistent with the
  existing n100 campaigns, not a new source of variance).
- **ONLY CHANGE**: the PLC's own loss-of-signal fail-safe (`plc_server.py`'s
  `INTERLOCK_FAILSAFE` block, reg9/`REG_INTERLOCK_HB`, `INTERLOCK_STALE_S=2.0s`, already
  present in the deployed image but gated OFF by default -- confirmed this session, see
  RECON-2 in `analysis/phase29/FINAL_REPORT_phase29.md` §0) is turned ON for this run only, by
  setting `INTERLOCK_FAILSAFE=1` as an environment variable on the `plc` service and
  recreating the `plc` and `ids` containers (`ids` shares `plc`'s network namespace via
  `network_mode: service:plc`, so it must be recreated too or its networking goes stale).
  **No code is rebuilt** -- the fail-safe logic already exists in the running image; only the
  env var changes. `docker-compose.yml` is reverted to its pre-experiment state and both
  containers recreated again immediately after this campaign finishes, so no other/future
  campaign is affected.
- Two harness changes requested, both additive/non-destructive to existing data:
  1. `watchdog.log` is **not deleted between trials** in this script (the original script
     deletes it every trial). Per-trial `SAFETY TRIP`/`SENSOR TAMPER` counts are computed by
     tracking each trial's starting line-offset and counting new lines after it, so the
     existing per-trial CSV columns stay comparable; the full, un-truncated
     `watchdog.log` is copied out at the very end as `figdata14/n100_hb_perfect_failsafe/watchdog_full.log`.
  2. Per-trial CPU% (not just `avail_mb`) is captured via `docker stats --no-stream` for all
     4 containers (plc, hmi, ids, attacker) at the same point `ram()` already samples
     `avail_mb`, appended to a new `figdata14/n100_hb_perfect_failsafe/cpu.log`.
- `figdata13/` is not touched. `figdata14/n100_hb_perfect/` (the original, fail-safe-OFF run)
  is not touched. Output: `figdata14/n100_hb_perfect_failsafe/`.
- Script: `analysis/phase29/fullstack_n100_failsafe.sh hb_perfect 100 45`.

## PLC fail-safe activation -- detection method (stated before running)
`plc_server.py` does not itself write a log line when its fail-safe fires (only the
external `watchdog.py` does, inside its own `SAFETY TRIP` branch). Rather than rebuild the
image to add one, fail-safe activation is identified **indirectly but unambiguously** from
existing telemetry: `watchdog.py` only ever sets `REG_SAFETY=1` in the same code path that
immediately logs `"SAFETY TRIP"` to `watchdog.log` -- the two cannot happen without each
other. So for a given trial: if `ground_<t>.csv`'s `safety` column reaches 1 at some point,
but that trial's `watchdog.log` segment has **zero** `"SAFETY TRIP"` lines, the trip must
have come from the PLC's own fail-safe, not the watchdog. This method, and its reasoning, is
stated here before running so it is not adjusted post hoc.

## Metrics to report (pre-registered)
- Interlock trip k/100 (any actor: watchdog OR PLC fail-safe -- `safety` ever reaches 1),
  with Clopper-Pearson 95% CI.
- PLC fail-safe activations k/100 (by the detection method above), with CI.
- Watchdog-only trips k/100 (for comparison with the original run), with CI.
- overflow95/100/120 k/100 with Clopper-Pearson 95% CI.
- peak mean/max (cm).
- Specifically: does any trial reproduce a stall where level stays >=95 with pump==1 for
  >10 continuous seconds without the watchdog logging a trip (the trial-52 pattern)? If yes,
  report whether the PLC fail-safe caught it and the time-to-safe (seconds from the stale
  heartbeat first exceeding INTERLOCK_STALE_S=2.0s, i.e. from the last watchdog heartbeat
  write before the stall, to `safety` reaching 1 in `ground_<t>.csv`).
- Side-by-side comparison with the original fail-safe-OFF `figdata14/n100_hb_perfect/` run
  (trip 98/100, overflow100 2/100, from the existing, untouched `metrics.csv`).

## Hypothesis (stated before running, not adjusted after)
Enabling the PLC-side stale-heartbeat fail-safe should not change ordinary trials (the
watchdog's own 0.5s-cadence trip is far faster than the 2.0s staleness window in the
overwhelming majority of samples, per this session's H1e finding that pump==0-at-trip-check
is usually a single, harmless, sub-second coincidence). It should specifically help only in
the rare case where the watchdog itself stalls or misses several consecutive cycles (trial
52's suspected, unproven mechanism, per H1c/H1e) -- predicted outcome: trip rate at or above
98/100 (not lower), with any newly-caught trial attributable to the PLC fail-safe rather than
the watchdog, and a bounded time-to-safe close to INTERLOCK_STALE_S=2.0s plus the SIS's own
reaction, i.e. on the order of a few seconds, not the ~12s gap trial 52 showed. If instead the
fail-safe fires on ordinary, harmless pump toggles (over-triggering), that would show up as a
HIGHER fail-safe-activation count than genuine-stall trials and would be reported as a
negative/noisy result, not hidden.

## Time estimate
~45s run + ~3s reset-latch sleep + ~2s drain-check sleep + ~4s attacker-container-restart
sleep + ~1-2s docker-exec/cp overhead per trial &asymp; ~55-58s/trial &times; 100 trials
&asymp; 92-97 minutes, plus ~2-3 minutes for container recreate (before) and revert (after).
**Total estimate: ~95-100 minutes.** Will run in the background and report when complete.
