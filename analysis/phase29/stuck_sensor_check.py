#!/usr/bin/env python3
"""
Phase 2.9 Task G (new, offline): stuck-sensor plausibility check on the off-path/independent
channel x_r.

Rule: alarm if pump==1 (actuator commanding fill) and x_r has NOT increased (x_r[t] <= x_r[t-1],
i.e. flat or falling) for N CONSECUTIVE seconds, N in {2,3,5}. This is a plausibility check,
not a model: it does not predict a rate, it only flags "the independent sensor disagrees with
what the actuator is doing" -- exactly the failure mode Task A found (a frozen x_r defeats both
the model-baseline AND, per Task B's freeze condition, the SIS's own trip logic).

READ-ONLY on existing data except the already-written figdata14/compromised_channel outputs,
which are reused for the freeze scenario via the SAME perturb()/virtual_replay() helpers
(imported, not re-implemented) from analysis/phase29/compromised_channel.py. New outputs only
under figdata14/stuck_sensor/.

N is picked on BENIGN data only (n=100 pre-attack windows, the 15 non-attack live trials, and
the 30 soak benign segments -- stated explicitly below), never on the freeze/attack data.
"""
import os, json, importlib.util
import numpy as np
import pandas as pd

OUT_DIR = "figdata14/stuck_sensor"
os.makedirs(OUT_DIR, exist_ok=True)
LOGF = open(os.path.join(OUT_DIR, "stuck_sensor_check.log"), "w")


def log(*a):
    s = " ".join(str(x) for x in a)
    print(s)
    LOGF.write(s + "\n")
    LOGF.flush()


_here = os.path.dirname(__file__)
# compromised_channel.py opens its OWN LOGF (figdata14/compromised_channel/
# compromised_channel.log) at MODULE level with mode "w" -- a plain import would truncate
# that already-written Task B output. Patch its OUT_DIR before exec so the import's own log
# write lands in a scratch dir instead, exactly as model_baseline.py does for sensitivity.py.
_cc_src = open(os.path.join(_here, "compromised_channel.py")).read()
_cc_src = _cc_src.replace('OUT_DIR = "figdata14/compromised_channel"',
                           f'OUT_DIR = "{OUT_DIR}/_cc29_scratch"')
_cc_src = _cc_src.replace('if __name__ == "__main__":\n    main()', '')
os.makedirs(os.path.join(OUT_DIR, "_cc29_scratch"), exist_ok=True)
_cc_abspath = os.path.join(_here, "compromised_channel.py")
cc29 = importlib.util.module_from_spec(
    importlib.util.spec_from_file_location("cc29", _cc_abspath))
exec(compile(_cc_src, _cc_abspath, "exec"), cc29.__dict__)

LEARN = cc29.LEARN
N100_DIR = cc29.N100_DIR
LIVE_DIR = "figdata13/live"
SOAK_DIR = "figdata13/soak"
clip = cc29.clip
perturb = cc29.perturb
PUMP_RATE_CM = cc29.PUMP_RATE_CM
DRAIN_RATE_CM = cc29.DRAIN_RATE_CM
SAFETY_LIMIT = cc29.SAFETY_LIMIT

Ns = [2, 3, 5]


def stuck_pred(x_r, pump, N):
    x_r = np.asarray(x_r, dtype=float)
    pump = np.asarray(pump, dtype=float)
    n = len(x_r)
    cond = np.zeros(n, dtype=bool)
    cond[1:] = (pump[1:] == 1) & (x_r[1:] <= x_r[:-1])
    run = 0
    out = np.zeros(n, dtype=int)
    for i in range(n):
        run = run + 1 if cond[i] else 0
        out[i] = 1 if run >= N else 0
    return out


def first_alarm_after(pred, trel, onset):
    atk = trel >= onset
    fired = np.where((pred == 1) & atk)[0]
    return (1, float(trel[fired[0]] - onset)) if len(fired) else (0, None)


def any_fired(pred):
    return int(bool(np.any(pred == 1)))


# ---------------------------------------------------------------------------
# benign FP pools (N selection data)
# ---------------------------------------------------------------------------

def n100_preattack_fp(N):
    met = pd.read_csv(os.path.join(N100_DIR, "metrics.csv")).set_index("trial")
    trials = list(met.index)
    fp = 0
    for t in trials:
        m = cc29.load_trial(t)
        pre = m[m["t_rel"] < LEARN]
        pred = stuck_pred(pre["g_level"].values, pre["g_pump"].values, N)
        fp += any_fired(pred)
    return fp, len(trials)


def live_benign_fp(N):
    tags = [f"ben_{i}" for i in range(1, 11)] + [f"imp_{i}" for i in range(1, 6)]
    fp = 0
    for tag in tags:
        df = pd.read_csv(f"{LIVE_DIR}/ticks_{tag}.csv").sort_values("op_t_rel")
        pred = stuck_pred(df["truth_max"].values, df["reg1_pump"].values, N)
        fp += any_fired(pred)
    return fp, len(tags)


def soak_fp(N):
    fp = 0
    n = 30
    for i in range(30):
        op = pd.read_csv(f"{SOAK_DIR}/hmiview_soak_{i}.csv").sort_values("t_rel").reset_index(drop=True)
        gr = pd.read_csv(f"{SOAK_DIR}/ground_soak_{i}.csv", header=None,
                          names=["t_rel", "g_level", "g_pump", "g_safety"]).sort_values("t_rel")
        m = pd.merge_asof(op, gr, on="t_rel", direction="nearest", tolerance=1.0).dropna(subset=["g_level"])
        pred = stuck_pred(m["g_level"].values, m["g_pump"].values, N)
        fp += any_fired(pred)
    return fp, n


# ---------------------------------------------------------------------------
# freeze-condition detection (reuses compromised_channel's perturb/virtual_replay)
# ---------------------------------------------------------------------------

def freeze_detection(N):
    met = pd.read_csv(os.path.join(N100_DIR, "metrics.csv")).set_index("trial")
    trials = list(met.index)
    det_k = 0
    lat_list = []
    for t in trials:
        m = cc29.load_trial(t)
        trel = m["t_rel"].values
        x_r_frozen = perturb(m["g_level"].values, trel, "freeze", None)
        pred = stuck_pred(x_r_frozen, m["g_pump"].values, N)
        fired, lat = first_alarm_after(pred, trel, LEARN)
        det_k += fired
        if fired:
            lat_list.append(lat)
    lat_arr = np.array(lat_list)
    n = len(trials)
    return {"detection_k_of_n": f"{det_k}/{n}", "detection_rate": det_k / n,
            "latency_after_freeze_s": {"n": len(lat_arr),
                                        "median": float(np.median(lat_arr)) if len(lat_arr) else None,
                                        "max": float(np.max(lat_arr)) if len(lat_arr) else None}}


def unperturbed_detection(N):
    met = pd.read_csv(os.path.join(N100_DIR, "metrics.csv")).set_index("trial")
    trials = list(met.index)
    det_k = 0
    lat_list = []
    for t in trials:
        m = cc29.load_trial(t)
        trel = m["t_rel"].values
        pred = stuck_pred(m["g_level"].values, m["g_pump"].values, N)
        fired, lat = first_alarm_after(pred, trel, LEARN)
        det_k += fired
        if fired:
            lat_list.append(lat)
    lat_arr = np.array(lat_list)
    n = len(trials)
    return {"detection_k_of_n": f"{det_k}/{n}", "detection_rate": det_k / n,
            "latency_after_onset_s": {"n": len(lat_arr),
                                       "median": float(np.median(lat_arr)) if len(lat_arr) else None,
                                       "max": float(np.max(lat_arr)) if len(lat_arr) else None}}


# ---------------------------------------------------------------------------
# virtual interlock forced by the stuck-sensor alarm, on the freeze condition
# ---------------------------------------------------------------------------

def virtual_replay_stuck_trip(trial_df, N):
    """Same structure as compromised_channel.virtual_replay, but the trip condition is the
    stuck-sensor alarm (N consecutive non-increasing x_r ticks while pump==1) on the FROZEN
    x_r, instead of the SAFETY_LIMIT>=95 test."""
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

    def frozen_at(i, onset_idx, vals):
        return vals[onset_idx] if i >= onset_idx else vals[i]

    onset_idx = int(np.searchsorted(trel, LEARN))

    i = 0
    while i <= real_trip_idx and i < n:
        xr_i = frozen_at(i, onset_idx, sim_level)
        xr_im1 = frozen_at(i - 1, onset_idx, sim_level) if i > 0 else xr_i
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
            sim_level[j] = clip(sim_level[j - 1] - DRAIN_RATE_CM)
    elif not never_really_trips:
        for j in range(real_trip_idx + 1, n):
            sim_level[j] = clip(sim_level[j - 1] + PUMP_RATE_CM)
            xr_j = frozen_at(j, onset_idx, sim_level)
            xr_jm1 = frozen_at(j - 1, onset_idx, sim_level)
            cond = (True) and (xr_j <= xr_jm1)   # pump still forced 1 in this branch
            run = run + 1 if cond else 0
            if (not tripped) and run >= N:
                tripped = True; virtual_trip_t = float(trel[j])
                for k in range(j + 1, n):
                    sim_level[k] = clip(sim_level[k - 1] - DRAIN_RATE_CM)
                break

    return {"virtual_trip_t": virtual_trip_t, "virtual_peak": float(np.max(sim_level)),
            "virtual_overflow95": int(np.max(sim_level) >= 95),
            "virtual_overflow100": int(np.max(sim_level) >= 100)}


def virtual_interlock_freeze(N):
    met = pd.read_csv(os.path.join(N100_DIR, "metrics.csv")).set_index("trial")
    trials = list(met.index)
    peaks, of95, of100, n_trip = [], 0, 0, 0
    for t in trials:
        m = cc29.load_trial(t)
        rep = virtual_replay_stuck_trip(m, N)
        peaks.append(rep["virtual_peak"])
        of95 += rep["virtual_overflow95"]; of100 += rep["virtual_overflow100"]
        if rep["virtual_trip_t"] is not None:
            n_trip += 1
    n = len(trials)
    return {"virtual_peak_cm": {"median": float(np.median(peaks)), "max": float(np.max(peaks))},
            "virtual_overflow95": cc29.cp_dict(of95, n), "virtual_overflow100": cc29.cp_dict(of100, n),
            "n_tripped": n_trip, "n_total": n}


def main():
    log("Phase 2.9 Task G: stuck-sensor plausibility check (alarm if pump=1 and x_r not "
        "increased for N consecutive seconds)")
    results = {}
    log("\n--- N selection: benign FP across n100 pre-attack (x100), live benign (x15), "
        "soak benign (x30) ---")
    for N in Ns:
        n100_k, n100_n = n100_preattack_fp(N)
        live_k, live_n = live_benign_fp(N)
        soak_k, soak_n = soak_fp(N)
        total_k = n100_k + live_k + soak_k
        total_n = n100_n + live_n + soak_n
        results[f"N{N}"] = {"n100_preattack_fp": f"{n100_k}/{n100_n}",
                             "live_benign_fp": f"{live_k}/{live_n}",
                             "soak_benign_fp": f"{soak_k}/{soak_n}",
                             "pooled_fp": f"{total_k}/{total_n}"}
        log(f"N={N}: n100_pre={n100_k}/{n100_n} live_benign={live_k}/{live_n} "
            f"soak={soak_k}/{soak_n} POOLED={total_k}/{total_n}")

    chosen_N = None
    for N in Ns:
        if results[f"N{N}"]["pooled_fp"].split("/")[0] == "0":
            chosen_N = N
            break
    if chosen_N is None:
        chosen_N = Ns[-1]
        log(f"NOTE: no tested N gave 0 pooled benign FP; falling back to the largest tested "
            f"N={chosen_N} (most conservative, still reported with its nonzero FP rate above).")
    else:
        log(f"CHOSEN N = {chosen_N} (smallest/most sensitive N with 0/{total_n} pooled benign FP).")

    log("\n--- detection on the freeze condition (Task B) and on unperturbed n100 attacks ---")
    for N in Ns:
        fz = freeze_detection(N)
        up = unperturbed_detection(N)
        results[f"N{N}"]["freeze_detection"] = fz
        results[f"N{N}"]["unperturbed_n100_detection"] = up
        log(f"N={N}: freeze_detection={fz['detection_k_of_n']} "
            f"lat_median={fz['latency_after_freeze_s']['median']} | "
            f"unperturbed_detection={up['detection_k_of_n']} "
            f"lat_median={up['latency_after_onset_s']['median']}")

    log(f"\n--- virtual interlock forced by this alarm, on the freeze condition, N={chosen_N} ---")
    vi = virtual_interlock_freeze(chosen_N)
    results["virtual_interlock_freeze_chosen_N"] = vi
    log(f"N={chosen_N}: virtual_peak_median={vi['virtual_peak_cm']['median']:.1f}cm "
        f"max={vi['virtual_peak_cm']['max']:.1f}cm overflow95={vi['virtual_overflow95']['k']}/"
        f"{vi['virtual_overflow95']['n']} overflow100={vi['virtual_overflow100']['k']}/"
        f"{vi['virtual_overflow100']['n']} tripped={vi['n_tripped']}/{vi['n_total']}")
    log("(compare: Task B's freeze condition under the SAFETY_LIMIT>=95 trip test never trips "
        "at all -- virtual_peak clips at 120cm, 0/100 tripped. This stuck-sensor alarm is "
        "designed specifically to close that gap.)")

    out = {"N_candidates": Ns, "chosen_N": chosen_N,
           "selection_rule": "smallest N with 0 pooled benign FP across n100 pre-attack (x100) "
                              "+ live benign/impairment (x15) + soak benign (x30); benign data "
                              "ONLY, never the freeze/attack data",
           "results": results}
    json.dump(out, open(os.path.join(OUT_DIR, "stuck_sensor_results.json"), "w"), indent=2)
    log(f"\nwritten to {OUT_DIR}/stuck_sensor_results.json")


if __name__ == "__main__":
    main()
