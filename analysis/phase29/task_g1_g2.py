#!/usr/bin/env python3
"""
Phase 2.9 follow-ups G1, G2 (offline, read-only except new figdata14/ outputs).

G1: composition of the 145 benign windows used to pick N=3 in stuck_sensor_check.py, plus
soak false-positive rate reported as alarms/hour (not just k/30 segments).

G2: slow-drift compromise of the off-path channel x_r: instead of freezing after onset
(Task B's "freeze"), x_r rises at a SLOW constant rate (0.5 or 1 cm/s) -- stealthier than a
dead-flat freeze. Reports stuck-check detection, cross-channel detection, and virtual
peak/overflow, reusing compromised_channel.py's new perturb(kind="drift") case and
virtual_replay (unchanged logic, works for any perturb kind) plus stuck_sensor_check.py's
stuck_pred()/virtual_replay_stuck_trip() (patched here to accept "drift" the same way freeze
is handled, via the same frozen_at()-equivalent lookup against the perturbed series).
"""
import os, json, importlib.util
import numpy as np
import pandas as pd

OUT_DIR = "figdata14/g1_g2_followup"
os.makedirs(OUT_DIR, exist_ok=True)
LOGF = open(os.path.join(OUT_DIR, "g1_g2.log"), "w")


def log(*a):
    s = " ".join(str(x) for x in a)
    print(s)
    LOGF.write(s + "\n")
    LOGF.flush()


_here = os.path.dirname(__file__)


def _load_patched(fname, out_dir_marker, new_out_dir):
    src = open(os.path.join(_here, fname)).read()
    src = src.replace(out_dir_marker, f'OUT_DIR = "{new_out_dir}"')
    src = src.replace('if __name__ == "__main__":\n    main()', '')
    abspath = os.path.join(_here, fname)
    mod = importlib.util.module_from_spec(importlib.util.spec_from_file_location(fname, abspath))
    exec(compile(src, abspath, "exec"), mod.__dict__)
    return mod


os.makedirs(os.path.join(OUT_DIR, "_cc29_scratch"), exist_ok=True)
os.makedirs(os.path.join(OUT_DIR, "_ss29_scratch"), exist_ok=True)
cc29 = _load_patched("compromised_channel.py", 'OUT_DIR = "figdata14/compromised_channel"',
                      os.path.join(OUT_DIR, "_cc29_scratch"))
# stuck_sensor_check.py itself re-imports compromised_channel.py with its own patching, so
# loading it standalone here is safe (it does not reuse our already-patched cc29 instance,
# but that only affects where ITS OWN scratch log lands, not correctness).
ss29 = _load_patched("stuck_sensor_check.py", 'OUT_DIR = "figdata14/stuck_sensor"',
                      os.path.join(OUT_DIR, "_ss29_scratch"))

N100_DIR = cc29.N100_DIR
LIVE_DIR = "figdata13/live"
SOAK_DIR = "figdata13/soak"
LEARN = cc29.LEARN
perturb = cc29.perturb
clip = cc29.clip
stuck_pred = ss29.stuck_pred
first_alarm_after = ss29.first_alarm_after
debounce = cc29.debounce
cp_dict = cc29.cp_dict
chosen_N = 3


def g1():
    log("=" * 90)
    log("G1: composition of the 145 benign windows used to pick N=3")
    n100_n = len(pd.read_csv(os.path.join(N100_DIR, "metrics.csv")))
    live_tags = [f"ben_{i}" for i in range(1, 11)] + [f"imp_{i}" for i in range(1, 6)]
    soak_n = len([f for f in os.listdir(SOAK_DIR) if f.startswith("ground_soak_")])
    log(f"n100 pre-attack windows (8s each, t_rel<{LEARN}): {n100_n}")
    log(f"live non-attack trials: {len(live_tags)} (10 ben_* + 5 imp_*)")
    log(f"soak benign segments: {soak_n} (ground_soak_0..{soak_n-1}.csv, ~600s each)")
    total = n100_n + len(live_tags) + soak_n
    log(f"TOTAL = {total}")

    log("\nsoak false positives reported as alarms/hour (not just k/segments):")
    total_hours = 0.0
    total_triggers = {2: 0, 3: 0, 5: 0}
    for i in range(soak_n):
        op = pd.read_csv(f"{SOAK_DIR}/hmiview_soak_{i}.csv").sort_values("t_rel").reset_index(drop=True)
        gr = pd.read_csv(f"{SOAK_DIR}/ground_soak_{i}.csv", header=None,
                          names=["t_rel", "g_level", "g_pump", "g_safety"]).sort_values("t_rel")
        m = pd.merge_asof(op, gr, on="t_rel", direction="nearest", tolerance=1.0).dropna(subset=["g_level"])
        dur_s = float(m["t_rel"].max() - m["t_rel"].min())
        total_hours += dur_s / 3600.0
        for N in (2, 3, 5):
            pred = stuck_pred(m["g_level"].values, m["g_pump"].values, N)
            # count RISING edges (new alarm events), not just "any fired"
            edges = int(np.sum((pred[1:] == 1) & (pred[:-1] == 0)))
            total_triggers[N] += edges
    log(f"total soak benign telemetry: {total_hours:.3f} hours across {soak_n} segments")
    for N in (2, 3, 5):
        rate = total_triggers[N] / total_hours if total_hours else float("nan")
        log(f"  N={N}: {total_triggers[N]} alarm events -> {rate:.3f} alarms/hour")

    return {"n100_preattack_windows": n100_n, "live_nonattack_trials": len(live_tags),
            "soak_segments": soak_n, "total": total,
            "soak_total_hours": total_hours,
            "soak_alarms_per_hour": {str(N): total_triggers[N] / total_hours for N in (2, 3, 5)}}


def virtual_replay_stuck_trip_drift(trial_df, N, kind, param):
    """Same structure as stuck_sensor_check.virtual_replay_stuck_trip, generalized to any
    perturb() kind (freeze or drift) instead of hardcoding freeze."""
    trel = trial_df["t_rel"].values
    g_level = trial_df["g_level"].values.astype(float)
    g_pump = trial_df["g_pump"].values.astype(int)
    g_safety = trial_df["g_safety"].values.astype(int)
    n = len(trel)
    real_trip_idx = int(np.argmax(g_safety >= 1)) if np.any(g_safety >= 1) else n - 1
    never_really_trips = not np.any(g_safety >= 1)

    sim_level = g_level.copy().astype(float)
    virtual_trip_t = None
    tripped = False
    run = 0

    i = 0
    while i <= real_trip_idx and i < n:
        xr_series = perturb(sim_level[:i + 1], trel[:i + 1], kind, param)
        xr_i = xr_series[-1]
        xr_im1 = xr_series[-2] if i > 0 else xr_i
        cond = (g_pump[i] == 1) and (xr_i <= xr_im1)
        run = run + 1 if cond else 0
        if (not tripped) and run >= N:
            tripped = True; virtual_trip_t = float(trel[i]); trip_idx = i
            break
        i += 1
    else:
        trip_idx = None

    if tripped:
        for j in range(trip_idx + 1, n):
            sim_level[j] = clip(sim_level[j - 1] - cc29.DRAIN_RATE_CM)
    elif not never_really_trips:
        for j in range(real_trip_idx + 1, n):
            sim_level[j] = clip(sim_level[j - 1] + cc29.PUMP_RATE_CM)
            xr_series = perturb(sim_level[:j + 1], trel[:j + 1], kind, param)
            cond = xr_series[-1] <= xr_series[-2]
            run = run + 1 if cond else 0
            if (not tripped) and run >= N:
                tripped = True; virtual_trip_t = float(trel[j])
                for k in range(j + 1, n):
                    sim_level[k] = clip(sim_level[k - 1] - cc29.DRAIN_RATE_CM)
                break

    return {"virtual_trip_t": virtual_trip_t, "virtual_peak": float(np.max(sim_level)),
            "virtual_overflow95": int(np.max(sim_level) >= 95),
            "virtual_overflow100": int(np.max(sim_level) >= 100)}


def g2():
    log("=" * 90)
    log("G2: slow-drift compromise of x_r (0.5 and 1 cm/s instead of freezing)")
    met = pd.read_csv(os.path.join(N100_DIR, "metrics.csv")).set_index("trial")
    trials = list(met.index)
    merged = {t: cc29.load_trial(t) for t in trials}
    results = {}
    for rate in (0.5, 1.0):
        log(f"\n--- drift rate = {rate} cm/s ---")
        # stuck-check detection (chosen N=3)
        stuck_det = 0; stuck_lat = []
        for t in trials:
            m = merged[t]
            trel = m["t_rel"].values
            x_r = perturb(m["g_level"].values, trel, "drift", rate)
            pred = stuck_pred(x_r, m["g_pump"].values, chosen_N)
            fired, lat = first_alarm_after(pred, trel, LEARN)
            stuck_det += fired
            if fired:
                stuck_lat.append(lat)
        # cross-channel detection (tau=5,K=1)
        cc_det = 0; cc_lat = []
        for t in trials:
            m = merged[t]
            trel = m["t_rel"].values
            x_r = perturb(m["g_level"].values, trel, "drift", rate)
            resid = x_r - m["level"].values
            pred = debounce(resid > 5.0, 1)
            fired, lat = first_alarm_after(pred, trel, LEARN)
            cc_det += fired
            if fired:
                cc_lat.append(lat)
        # virtual interlock (SIS trip on SAFETY_LIMIT>=95 using the drifting x_r)
        peaks, of95, of100, n_trip = [], 0, 0, 0
        for t in trials:
            rep = cc29.virtual_replay(merged[t], "drift", rate)
            peaks.append(rep["virtual_peak"])
            of95 += rep["virtual_overflow95"]; of100 += rep["virtual_overflow100"]
            if rep["virtual_trip_t"] is not None:
                n_trip += 1
        n = len(trials)
        rec = {
            "stuck_check_detection": cp_dict(stuck_det, n),
            "stuck_check_latency_median_s": float(np.median(stuck_lat)) if stuck_lat else None,
            "cross_channel_detection": cp_dict(cc_det, n),
            "cross_channel_latency_median_s": float(np.median(cc_lat)) if cc_lat else None,
            "virtual_interlock_peak_median_max": [float(np.median(peaks)), float(np.max(peaks))],
            "virtual_overflow95": cp_dict(of95, n), "virtual_overflow100": cp_dict(of100, n),
            "virtual_sis_tripped": f"{n_trip}/{n}",
        }
        results[f"rate_{rate}"] = rec
        log(f"stuck_check: {stuck_det}/{n} (lat_median={rec['stuck_check_latency_median_s']}) | "
            f"cross_channel: {cc_det}/{n} (lat_median={rec['cross_channel_latency_median_s']}) | "
            f"virtual: peak_median={rec['virtual_interlock_peak_median_max'][0]:.1f} "
            f"peak_max={rec['virtual_interlock_peak_median_max'][1]:.1f} "
            f"overflow95={of95}/{n} overflow100={of100}/{n} sis_tripped={n_trip}/{n}")
    return results


def main():
    out = {"G1": g1(), "G2": g2()}
    json.dump(out, open(os.path.join(OUT_DIR, "g1_g2_results.json"), "w"), indent=2)
    log(f"\nwritten to {OUT_DIR}/g1_g2_results.json")


if __name__ == "__main__":
    main()
