#!/usr/bin/env python3
"""
Phase 2.9 H1d/H1e (offline, read-only; formalizes the ad-hoc computation reported in chat
into a saved script + JSON, per the project rule that every number comes from a script run
in this session with saved outputs).

H1d: offline counterfactual on every n=100 full-stack trial of hb_perfect, poll_sync and
multi_reg: recompute the interlock trip using a LEVEL-ONLY rule (trip iff recorded true
safe_level ever reaches >=95), from ground_*.csv (samp_interlock.py's level column, itself
max(primary,redundant), loopback-sampled, unspoofable -- see H1b/H1c). Compare against the
BEFORE count already recorded in each campaign's metrics.csv overflow95 column (the pump==1-
gated watchdog.py trip). Also scores this same level-only rule for false trips on all 145
benign windows (n100 pre-attack + live non-attack + soak).

H1e: for multi_reg, pull the true pump trace in the pre-trip window of EVERY tripped trial
and report the pooled pump==1 rate, to compare quantitatively against hb_perfect's (already
known: 1/100 trials show any toggle, trial 52 only).
"""
import os, glob
import numpy as np
import pandas as pd

OUT_DIR = "figdata14/h1d_h1e"
os.makedirs(OUT_DIR, exist_ok=True)
LOGF = open(os.path.join(OUT_DIR, "h1d_h1e.log"), "w")


def log(*a):
    s = " ".join(str(x) for x in a)
    print(s)
    LOGF.write(s + "\n")
    LOGF.flush()


PROFILES = {
    "multi_reg": "figdata13/n100",
    "hb_perfect": "figdata14/n100_hb_perfect",
    "poll_sync": "figdata14/n100_poll_sync",
}
LIVE_DIR = "figdata13/live"
SOAK_DIR = "figdata13/soak"


def load_ground(d, t):
    return pd.read_csv(os.path.join(d, f"ground_{t}.csv"), header=None,
                        names=["t_rel", "level", "pump", "safety"]).sort_values("t_rel")


def h1d():
    out = {}
    for prof, d in PROFILES.items():
        met = pd.read_csv(os.path.join(d, "metrics.csv")).set_index("trial")
        trials = list(met.index)
        # BEFORE: the real pump==1-gated watchdog.py defense -- did it trip at all (trip_time_s
        # recorded)? AFTER: the level-only counterfactual rule trips iff ground level ever
        # reaches >=95, recomputed independently from ground_*.csv (not read from metrics.csv).
        before_trip = int(met["trip_time_s"].notna().sum())
        before_trip_wd_counter = int((met["watchdog_trips"] > 0).sum())
        overflow100_truth = int(met["overflow100"].sum())
        after_trip95 = 0
        after_trip100 = 0
        for t in trials:
            g = load_ground(d, t)
            if (g["level"] >= 95).any():
                after_trip95 += 1
            if (g["level"] >= 100).any():
                after_trip100 += 1
        n = len(trials)
        out[prof] = {"n": n,
                     "watchdog_trip_before_k": before_trip,
                     "watchdog_trips_counter_gt0_k": before_trip_wd_counter,
                     "levelonly_trip_after_k": after_trip95,
                     "overflow100_ground_truth_k": overflow100_truth,
                     "levelonly_overflow100_after_k": after_trip100}
        log(f"{prof}: n={n} watchdog_trip(before)={before_trip}/{n} "
            f"level-only_trip(after)={after_trip95}/{n} "
            f"[overflow100 ground truth={overflow100_truth}/{n}, unaffected by rule choice]")

    # benign false trips of the level-only rule (a benign tank near setpoint should never hit
    # 95). n100 pre-attack window: the first LEARN=8.0s of every multi_reg n100 trial, before
    # the attacker's perturbation is assumed active -- SAME 100-trial pool used by the
    # established "145 benign windows" convention (task_g3.py's benign_false_trips()), so the
    # pooled totals below reproduce that same 100+15+30=145 denominator for THIS rule.
    LEARN = 8.0
    n100_fp = 0
    n100_checked = 0
    met_mr = pd.read_csv(os.path.join(PROFILES["multi_reg"], "metrics.csv")).set_index("trial")
    for t in list(met_mr.index):
        g = load_ground(PROFILES["multi_reg"], t)
        pre = g[g["t_rel"] < LEARN]
        if pre.empty:
            continue
        n100_checked += 1
        if (pre["level"] >= 95).any():
            n100_fp += 1
    log(f"n100 pre-attack (t_rel<{LEARN}s, multi_reg pool) false trips (level-only rule): "
        f"{n100_fp}/{n100_checked}")

    live_tags = [f"ben_{i}" for i in range(1, 11)] + [f"imp_{i}" for i in range(1, 6)]
    live_fp = 0
    live_checked = 0
    for tag in live_tags:
        tfile = f"{LIVE_DIR}/ticks_{tag}.csv"
        if not os.path.exists(tfile):
            continue
        live_checked += 1
        g = pd.read_csv(tfile)
        if (g["truth_max"] >= 95).any():
            live_fp += 1
    soak_fp = 0
    soak_n = 0
    for i in range(30):
        gfile = f"{SOAK_DIR}/ground_soak_{i}.csv"
        if not os.path.exists(gfile):
            continue
        soak_n += 1
        g = pd.read_csv(gfile, header=None, names=["t_rel", "level", "pump", "safety"])
        if (g["level"] >= 95).any():
            soak_fp += 1
    pooled_fp = n100_fp + live_fp + soak_fp
    pooled_n = n100_checked + live_checked + soak_n
    log(f"benign false trips (level-only rule): n100_pre={n100_fp}/{n100_checked} "
        f"live={live_fp}/{live_checked} soak={soak_fp}/{soak_n} POOLED={pooled_fp}/{pooled_n}")
    out["benign_false_trips_levelonly"] = {
        "n100_pre_fp": n100_fp, "n100_pre_n_checked": n100_checked,
        "live_fp": live_fp, "live_n_checked": live_checked,
        "soak_fp": soak_fp, "soak_n_checked": soak_n,
        "pooled_fp": pooled_fp, "pooled_n": pooled_n}
    return out


def h1e():
    """
    Precise version, same convention as the H1c trial-52 analysis: resample each trial's
    10Hz ground truth down to the watchdog's own 0.5s sampling instants, then look only at
    the samples where level>=95 (the watchdog's trip-eligible window) and count pump==1 vs
    pump==0 AT THOSE INSTANTS, pooled over every trial (tripped or not) per profile. This
    supersedes an earlier, cruder ad-hoc '10s-window-before-trip' measure (not saved to a
    script) that over-counted ordinary pre-attack controller toggling as if it were a
    trip-time race; it is not reproducible and is retracted here in favor of this script's
    number.
    """
    out = {}
    for prof, d in PROFILES.items():
        met = pd.read_csv(os.path.join(d, "metrics.csv")).set_index("trial")
        trials = list(met.index)
        total_95_samples = 0
        pump1_at_95 = 0
        pump0_at_95 = 0
        trials_with_pump0_at_95 = 0
        for t in trials:
            g = load_ground(d, t).reset_index(drop=True)
            g_idx = g.set_index(pd.to_timedelta(g["t_rel"], unit="s"))
            resampled = g_idx.resample("0.5s").nearest()
            at95 = resampled[resampled["level"] >= 95]
            if at95.empty:
                continue
            total_95_samples += len(at95)
            n1 = int((at95["pump"] == 1).sum())
            n0 = int((at95["pump"] == 0).sum())
            pump1_at_95 += n1
            pump0_at_95 += n0
            if n0 > 0:
                trials_with_pump0_at_95 += 1
        rate = pump1_at_95 / total_95_samples if total_95_samples else None
        out[prof] = {"n": len(trials), "total_level_ge95_samples_at_0.5s_cadence": total_95_samples,
                     "pump1_at_ge95": pump1_at_95, "pump0_at_ge95": pump0_at_95,
                     "pump1_rate_at_ge95": rate,
                     "trials_with_any_pump0_while_ge95": trials_with_pump0_at_95}
        log(f"{prof}: level>=95 samples (0.5s cadence) = {total_95_samples}, pump==1 at those "
            f"instants = {pump1_at_95} ({rate:.4f}), pump==0 = {pump0_at_95}, "
            f"trials with >=1 such pump==0 sample = {trials_with_pump0_at_95}/{len(trials)}")
    return out


def main():
    out = {"h1d_levelonly_counterfactual": h1d(), "h1e_pump_trace_by_profile": h1e()}
    import json
    json.dump(out, open(os.path.join(OUT_DIR, "h1d_h1e_results.json"), "w"), indent=2)
    log(f"\n-> {OUT_DIR}/h1d_h1e_results.json")


if __name__ == "__main__":
    main()
