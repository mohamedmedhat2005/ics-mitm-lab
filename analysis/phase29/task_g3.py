#!/usr/bin/env python3
"""
Phase 2.9 follow-up G3 (offline, read-only except new figdata14/ outputs).

Part 1: consolidate the already-computed virtual-interlock outcome (SAFETY_LIMIT>=95 trip
rule) for every Task B condition + G2's two slow-drift conditions, into one table (no
recomputation -- read from the existing JSON outputs).

Part 2: a NEW counterfactual interlock design, scored offline: the latch is forced when the
CROSS-CHANNEL ALARM fires (resid=x_r-x_o>tau, debounced K) instead of the raw
SAFETY_LIMIT>=95 test on x_r. Reports virtual peak/overflow under every attack/compromise
condition (unperturbed multi_reg, all 8 Task B conditions, both G2 drift rates), for tau=5,
K in {1,2}; and benign false trips on all 145 benign windows (n100 pre-attack x100 + live
non-attack x15 + soak x30) plus soak reported separately as trips/hour.
"""
import os, json, importlib.util
import numpy as np
import pandas as pd

OUT_DIR = "figdata14/g3_followup"
os.makedirs(OUT_DIR, exist_ok=True)
LOGF = open(os.path.join(OUT_DIR, "g3.log"), "w")


def log(*a):
    s = " ".join(str(x) for x in a)
    print(s)
    LOGF.write(s + "\n")
    LOGF.flush()


_here = os.path.dirname(__file__)


def _load_patched(fname, marker, new_out_dir):
    src = open(os.path.join(_here, fname)).read()
    src = src.replace(marker, f'OUT_DIR = "{new_out_dir}"')
    src = src.replace('if __name__ == "__main__":\n    main()', '')
    abspath = os.path.join(_here, fname)
    mod = importlib.util.module_from_spec(importlib.util.spec_from_file_location(fname, abspath))
    exec(compile(src, abspath, "exec"), mod.__dict__)
    return mod


os.makedirs(os.path.join(OUT_DIR, "_cc29_scratch"), exist_ok=True)
cc29 = _load_patched("compromised_channel.py", 'OUT_DIR = "figdata14/compromised_channel"',
                      os.path.join(OUT_DIR, "_cc29_scratch"))

N100_DIR = cc29.N100_DIR
LIVE_DIR = "figdata13/live"
SOAK_DIR = "figdata13/soak"
LEARN = cc29.LEARN
perturb = cc29.perturb
clip = cc29.clip
debounce = cc29.debounce
cp_dict = cc29.cp_dict
PUMP_RATE_CM = cc29.PUMP_RATE_CM
DRAIN_RATE_CM = cc29.DRAIN_RATE_CM


def part1_consolidate():
    log("=" * 90)
    log("PART 1: consolidated virtual-interlock outcome (SAFETY_LIMIT>=95 trip rule), "
        "Task B conditions + G2 drift conditions (read from existing outputs, not recomputed)")
    b = json.load(open("figdata14/compromised_channel/compromised_channel_results.json"))
    g = json.load(open("figdata14/g1_g2_followup/g1_g2_results.json"))
    table = {}
    for cond, rec in b["conditions"].items():
        vi = rec["virtual_interlock"]
        table[cond] = {"peak_median": vi["virtual_peak_cm"]["median"],
                       "peak_max": vi["virtual_peak_cm"]["max"],
                       "overflow95": f"{vi['virtual_overflow95']['k']}/{vi['virtual_overflow95']['n']}",
                       "overflow100": f"{vi['virtual_overflow100']['k']}/{vi['virtual_overflow100']['n']}",
                       "overflow120": f"{vi['virtual_overflow120']['k']}/{vi['virtual_overflow120']['n']}"}
    for rate_key, rec in g["G2"].items():
        pm, pmax = rec["virtual_interlock_peak_median_max"]
        table[f"drift_{rate_key.split('_')[1]}"] = {
            "peak_median": pm, "peak_max": pmax,
            "overflow95": f"{rec['virtual_overflow95']['k']}/{rec['virtual_overflow95']['n']}",
            "overflow100": f"{rec['virtual_overflow100']['k']}/{rec['virtual_overflow100']['n']}",
            "overflow120": "N/A (not computed for drift, see G2 script)"}
    for cond, rec in table.items():
        log(f"  {cond}: peak_median={rec['peak_median']} peak_max={rec['peak_max']} "
            f"overflow95={rec['overflow95']} overflow100={rec['overflow100']} "
            f"overflow120={rec['overflow120']}")
    return table


def virtual_replay_ccalarm(trial_df, tau, K, kind, param):
    """SIS trip condition = cross-channel alarm (resid=x_r-x_o>tau, debounced K) instead of
    raw SAFETY_LIMIT>=95 on x_r. Real trajectory used up to the REAL trip index (trustworthy,
    same convention as compromised_channel.virtual_replay); if the cross-channel alarm fires
    before the real trip, model-simulate pump=0,valve=1 from there; if it fires after (or
    never), continue forcing from the real trip point until it does (or never, capped)."""
    trel = trial_df["t_rel"].values
    g_level = trial_df["g_level"].values.astype(float)
    g_pump = trial_df["g_pump"].values.astype(int)
    g_safety = trial_df["g_safety"].values.astype(int)
    x_o = trial_df["level"].values.astype(float)
    n = len(trel)
    real_trip_idx = int(np.argmax(g_safety >= 1)) if np.any(g_safety >= 1) else n - 1
    never_really_trips = not np.any(g_safety >= 1)

    sim_level = g_level.copy().astype(float)

    def cc_pred_upto(i):
        x_r_i = perturb(sim_level[:i + 1], trel[:i + 1], kind, param)
        resid = x_r_i - x_o[:i + 1]
        return debounce(resid > tau, K)

    virtual_trip_t = None
    tripped = False
    trip_idx = None
    for i in range(0, min(real_trip_idx, n - 1) + 1):
        pred = cc_pred_upto(i)
        if pred[-1] == 1:
            tripped = True; virtual_trip_t = float(trel[i]); trip_idx = i
            break

    if tripped:
        for j in range(trip_idx + 1, n):
            sim_level[j] = clip(sim_level[j - 1] - DRAIN_RATE_CM)
    elif not never_really_trips:
        for j in range(real_trip_idx + 1, n):
            sim_level[j] = clip(sim_level[j - 1] + PUMP_RATE_CM)
            pred = cc_pred_upto(j)
            if pred[-1] == 1:
                tripped = True; virtual_trip_t = float(trel[j])
                for k in range(j + 1, n):
                    sim_level[k] = clip(sim_level[k - 1] - DRAIN_RATE_CM)
                break

    return {"virtual_trip_t": virtual_trip_t, "virtual_peak": float(np.max(sim_level)),
            "virtual_overflow95": int(np.max(sim_level) >= 95),
            "virtual_overflow100": int(np.max(sim_level) >= 100),
            "virtual_overflow120": int(np.max(sim_level) >= 120)}


CONDITIONS = [("none", 0), ("bias", -5), ("bias", -2), ("bias", 2), ("bias", 5),
              ("delay", 1), ("delay", 2), ("delay", 4), ("freeze", None),
              ("drift", 0.5), ("drift", 1.0)]


def part2_ccalarm_interlock():
    log("=" * 90)
    log("PART 2: NEW counterfactual -- latch forced on CROSS-CHANNEL ALARM (tau=5, K in {1,2})")
    met = pd.read_csv(os.path.join(N100_DIR, "metrics.csv")).set_index("trial")
    trials = list(met.index)
    merged = {t: cc29.load_trial(t) for t in trials}
    n = len(trials)
    results = {}
    for K in (1, 2):
        for kind, param in CONDITIONS:
            key = f"K{K}_{kind}" + (f"_{param}" if param not in (None, 0) else "")
            peaks, of95, of100, of120, n_trip = [], 0, 0, 0, 0
            for t in trials:
                rep = virtual_replay_ccalarm(merged[t], 5.0, K, kind, param if param else 0)
                peaks.append(rep["virtual_peak"])
                of95 += rep["virtual_overflow95"]; of100 += rep["virtual_overflow100"]
                of120 += rep["virtual_overflow120"]
                if rep["virtual_trip_t"] is not None:
                    n_trip += 1
            results[key] = {
                "peak_median": float(np.median(peaks)), "peak_max": float(np.max(peaks)),
                "reached_trip_level": cp_dict(of95, n), "overflow100": cp_dict(of100, n),
                "overflow120": cp_dict(of120, n), "n_tripped": f"{n_trip}/{n}",
            }
            log(f"{key}: peak_median={results[key]['peak_median']:.1f} "
                f"peak_max={results[key]['peak_max']:.1f} "
                f"overflow95={of95}/{n} overflow100={of100}/{n} overflow120={of120}/{n} "
                f"tripped={n_trip}/{n}")
    return results


def benign_false_trips():
    log("=" * 90)
    log("Benign false trips (cross-channel-triggered latch, tau=5, K=1 and K=2) on all 145 "
        "benign windows + soak reported separately as trips/hour")
    met = pd.read_csv(os.path.join(N100_DIR, "metrics.csv")).set_index("trial")
    trials = list(met.index)
    out = {}
    for K in (1, 2):
        n100_fp = 0
        for t in trials:
            m = cc29.load_trial(t)
            pre = m[m["t_rel"] < LEARN]
            resid = (pre["g_level"] - pre["level"]).values
            pred = debounce(resid > 5.0, K)
            n100_fp += int(np.any(pred == 1))

        live_tags = [f"ben_{i}" for i in range(1, 11)] + [f"imp_{i}" for i in range(1, 6)]
        live_fp = 0
        for tag in live_tags:
            df = pd.read_csv(f"{LIVE_DIR}/ticks_{tag}.csv").sort_values("op_t_rel")
            pred = debounce((df["residual"].values > 5.0), K)
            live_fp += int(np.any(pred == 1))

        soak_fp = 0; soak_trip_events = 0; soak_hours = 0.0
        for i in range(30):
            op = pd.read_csv(f"{SOAK_DIR}/hmiview_soak_{i}.csv").sort_values("t_rel").reset_index(drop=True)
            gr = pd.read_csv(f"{SOAK_DIR}/ground_soak_{i}.csv", header=None,
                              names=["t_rel", "g_level", "g_pump", "g_safety"]).sort_values("t_rel")
            m = pd.merge_asof(op, gr, on="t_rel", direction="nearest", tolerance=1.0).dropna(subset=["g_level"])
            dur_s = float(m["t_rel"].max() - m["t_rel"].min())
            soak_hours += dur_s / 3600.0
            resid = (m["g_level"] - m["level"]).values
            pred = debounce(resid > 5.0, K)
            soak_fp += int(np.any(pred == 1))
            soak_trip_events += int(np.sum((pred[1:] == 1) & (pred[:-1] == 0)))

        total_fp = n100_fp + live_fp + soak_fp
        total_n = len(trials) + len(live_tags) + 30
        out[f"K{K}"] = {
            "n100_preattack_fp": f"{n100_fp}/{len(trials)}", "live_fp": f"{live_fp}/{len(live_tags)}",
            "soak_fp_segments": f"{soak_fp}/30", "pooled_fp_145": f"{total_fp}/{total_n}",
            "soak_trips_per_hour": soak_trip_events / soak_hours if soak_hours else None,
            "soak_hours": soak_hours,
        }
        log(f"K={K}: n100_pre={n100_fp}/{len(trials)} live={live_fp}/{len(live_tags)} "
            f"soak={soak_fp}/30 POOLED={total_fp}/{total_n} "
            f"soak_trips/hour={out[f'K{K}']['soak_trips_per_hour']:.3f}")
    return out


def main():
    out = {"part1_safety_limit_trip_consolidated": part1_consolidate(),
           "part2_ccalarm_trip": part2_ccalarm_interlock(),
           "benign_false_trips": benign_false_trips()}
    json.dump(out, open(os.path.join(OUT_DIR, "g3_results.json"), "w"), indent=2)
    log(f"\nwritten to {OUT_DIR}/g3_results.json")


if __name__ == "__main__":
    main()
