#!/usr/bin/env python3
"""
Phase 2.9 Part 1 Task B: partial compromise of the trusted/independent channel x_r.

READ-ONLY on existing n=100 campaign data (figdata13/n100). New outputs only under
figdata14/compromised_channel/. Does not touch figdata13/ or any committed result file.

Scenario: the attacker ALSO manages to bias, delay, or freeze the reading the watchdog/cross-
channel detector uses as the trusted channel x_r (g_level), while the WRITE path (pump/valve
commands) stays uncompromised exactly as in the real campaign -- i.e. only sensing, not
actuation, is further attacked. Three perturbations, applied over the WHOLE trial (not just
post-onset, so a bias is visible as benign FP too, per the task spec):
  - constant bias b in {-5,-2,+2,+5} cm
  - delay d in {1,2,4} s (x_r at time t reports the value from t-d)
  - frozen x_r after onset (x_r held at its value at t=LEARN=8.0s)

For each case:
  (1) cross-channel detector (tau=5cm, K=1, signed resid = x_r_perturbed - x_o, strict >,
      identical convention to indep_channel_detect.py / sensitivity.py) re-scored with the
      PERTURBED x_r: detection k/100, benign FP k/100, lead time (median/min), alarm-before-
      trip count. Detector stays one-sided/signed (resid > tau), so a NEGATIVE bias is
      invisible to it by construction -- stated explicitly in the output, not hidden.
  (2) a virtual interlock REPLAY: the watchdog's own trip decision (defense/watchdog.py line
      26: `safe_level >= SAFETY_LIMIT(=95) and pump==1`) is recomputed using the PERTURBED x_r
      instead of the real one, forward-simulated with the SAME plant model as Task A
      (level[t+1]=clip(level[t]+2*pump[t]-1*valve[t],0,120)), because a virtual trip time that
      differs from the real one invalidates reusing the real post-onset trajectory (the real
      trajectory already reflects the REAL watchdog's real-time trip). The pre-onset portion
      (bang-bang control, unaffected) is taken from logged data; post-onset, the pump/valve
      commands follow the true attack-forcing law (pump=1,valve=0, as in fdi27.py's
      force_pump(), non-duty for ATTACK_TYPE=multi_reg) UNTIL the virtual trip, then pump=0,
      valve=1 (plc_server.py's safety override) for the rest of the trial. Reports virtual peak
      level and virtual overflow k/100 at the SAME thresholds metrics.csv uses (95/100/120cm).
      Explicitly labelled: the interlock part is EMULATED OFFLINE, not re-run live.

VALIDATION (must pass before the perturbed numbers are trusted): replay with b=0, d=0, no
freeze must reproduce each trial's real trip_time_s and peak_cm (from figdata13/n100/
metrics.csv) within tolerance, since in that case the "virtual" x_r equals the real one.
"""
import os, json, importlib.util
import numpy as np
import pandas as pd

SEED = 42
LEARN = 8.0
TANK_MAX_CM = 100
PUMP_RATE_CM = 2
DRAIN_RATE_CM = 1
SAFETY_LIMIT = 95   # defense/watchdog.py: SAFETY_LIMIT = TANK_MAX_CM(100) - 5

N100_DIR = "figdata13/n100"
OUT_DIR = "figdata14/compromised_channel"
os.makedirs(OUT_DIR, exist_ok=True)

_here = os.path.dirname(__file__)
_src = open(os.path.join(_here, "..", "phase27", "sensitivity.py")).read()
_src = _src.replace('OUT_DIR = "figdata13/sensitivity"',
                     f'OUT_DIR = "{OUT_DIR}/_sens27_scratch"')
os.makedirs(os.path.join(OUT_DIR, "_sens27_scratch"), exist_ok=True)
sens27 = importlib.util.module_from_spec(
    importlib.util.spec_from_file_location("sens27b", "sensitivity.py"))
exec(compile(_src, "sensitivity.py", "exec"), sens27.__dict__)
debounce = sens27.debounce
first_alarm_after = sens27.first_alarm_after
any_fired_before = sens27.any_fired_before
cp_dict = sens27.cp_dict

LOGF = open(os.path.join(OUT_DIR, "compromised_channel.log"), "w")


def log(*a):
    s = " ".join(str(x) for x in a)
    print(s)
    LOGF.write(s + "\n")
    LOGF.flush()


def clip(x):
    return max(0, min(x, TANK_MAX_CM + 20))


GNAMES = ["t_rel", "g_level", "g_pump", "g_safety"]


def load_trial(t):
    op = pd.read_csv(f"{N100_DIR}/hmiview_{t}.csv").sort_values("t_rel").reset_index(drop=True)
    gr = pd.read_csv(f"{N100_DIR}/ground_{t}.csv", header=None, names=GNAMES).sort_values("t_rel")
    m = pd.merge_asof(op, gr, on="t_rel", direction="nearest", tolerance=1.0)
    m = m.dropna(subset=["g_level"]).reset_index(drop=True)
    return m


def perturb(x, t_rel, kind, param):
    """x: real g_level array aligned to t_rel (1Hz-ish grid, index order = time order)."""
    x = np.asarray(x, dtype=float)
    if kind == "none":
        return x.copy()
    if kind == "bias":
        return x + param
    if kind == "delay":
        d = int(round(param))  # t_rel grid here is ~1s steps, so d seconds = d samples
        out = np.empty_like(x)
        out[:d] = x[0]
        out[d:] = x[:-d] if d > 0 else x
        return out
    if kind == "freeze":
        idx = np.searchsorted(t_rel, LEARN)
        out = x.copy()
        if idx < len(out):
            out[idx:] = x[idx]
        return out
    if kind == "drift":
        # G2: instead of freezing x_r at onset, let it drift upward at a SLOW, constant rate
        # (cm/s) that is far below the real PUMP_RATE_CM=2cm/s -- a stealthier version of
        # "stuck sensor" where the compromised channel still advances, just too slowly to be
        # physically consistent with pump=1 continuously (real system is clipped at integer
        # cm, matching the sensors elsewhere in this project).
        idx = np.searchsorted(t_rel, LEARN)
        out = x.copy()
        if idx < len(out):
            base = x[idx]
            t0 = t_rel[idx]
            out[idx:] = base + np.floor(param * (t_rel[idx:] - t0) + 1e-9)
        return out
    raise ValueError(kind)


def virtual_replay(trial_df, kind, param):
    """Forward-simulates the plant under the counterfactual that the watchdog sees the
    PERTURBED x_r instead of the real one, recomputing when the SIS trip fires.

    Up to the REAL trip index (first g_safety==1 in the logged data, or end of trial if it
    never trips), the real physical trajectory (g_level) and real g_pump are used AS LOGGED
    -- full fidelity, no model assumption needed, since the write path (attacker forcing) is
    uncompromised and already correctly reflected in the real data up to that point. The
    virtual trip condition (x_r_perturbed>=95 and pump==1) is evaluated against this same real
    trajectory tick by tick. Two cases after that:
      - virtual trip fires AT OR BEFORE the real trip index: model-simulate forward from the
        virtual trip tick with pump=0,valve=1 (SIS acts earlier than it really did).
      - virtual trip has not fired by the real trip index (bias negative / delay positive
        pushes the perceived crossing later than reality): the real post-real-trip data no
        longer applies (it already reflects the REAL SIS forcing pump=0 there), so continue
        the plant model from the real-trip-index level with pump=1,valve=0 (attacker still
        forcing, exactly as fdi27.py's force_pump() does, independent of what the watchdog
        believes) until the virtual trip fires, then pump=0,valve=1 for the rest."""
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

    # phase 1: walk the REAL trajectory up to real_trip_idx, checking the virtual trip test
    i = 0
    while i <= real_trip_idx and i < n:
        x_r_virtual_i = perturb(sim_level[:i + 1], trel[:i + 1], kind, param)[-1]
        if (not tripped) and x_r_virtual_i >= SAFETY_LIMIT and g_pump[i] == 1:
            tripped = True
            virtual_trip_t = float(trel[i])
            trip_idx = i
            break
        i += 1
    else:
        trip_idx = None

    if tripped:
        # SIS acts at trip_idx (<= real_trip_idx): simulate pump=0,valve=1 onward
        for j in range(trip_idx + 1, n):
            sim_level[j] = clip(sim_level[j - 1] - DRAIN_RATE_CM)
    elif not never_really_trips:
        # virtual trip hasn't fired by the time the REAL SIS tripped: keep forcing
        # (pump=1,valve=0) from real_trip_idx onward, independent of the real post-trip decline
        for j in range(real_trip_idx + 1, n):
            sim_level[j] = clip(sim_level[j - 1] + PUMP_RATE_CM - 0)
            x_r_virtual_j = perturb(sim_level[:j + 1], trel[:j + 1], kind, param)[-1]
            if (not tripped) and x_r_virtual_j >= SAFETY_LIMIT:
                tripped = True
                virtual_trip_t = float(trel[j])
                for k in range(j + 1, n):
                    sim_level[k] = clip(sim_level[k - 1] - DRAIN_RATE_CM)
                break
        # if still never tripped, forcing (+2/s, uncapped except at TANK_MAX_CM+20=120) continues
        # to the end of the logged window -- "never tripped" in this replay's horizon.

    return {
        "sim_level": sim_level, "trel": trel,
        "virtual_trip_t": virtual_trip_t,
        "virtual_peak": float(np.max(sim_level)),
        "virtual_overflow95": int(np.max(sim_level) >= 95),
        "virtual_overflow100": int(np.max(sim_level) >= 100),
        "virtual_overflow120": int(np.max(sim_level) >= 120),
    }


def validate(trials, merged, met):
    log("=" * 90)
    log("VALIDATION: replay with b=0,d=0,no-freeze must reproduce real trip_time_s/peak_cm")
    diffs_trip, diffs_peak = [], []
    bad = []
    for t in trials:
        rep = virtual_replay(merged[t], "none", 0)
        real_trip = met.loc[t, "trip_time_s"]
        real_peak = met.loc[t, "peak_cm"]
        if pd.notna(real_trip) and rep["virtual_trip_t"] is not None:
            d = abs(rep["virtual_trip_t"] - float(real_trip))
            diffs_trip.append(d)
            if d > 1.5:
                bad.append((t, "trip", d))
        dp = abs(rep["virtual_peak"] - float(real_peak))
        diffs_peak.append(dp)
        if dp > 5:
            bad.append((t, "peak", dp))
    log(f"trip_time_s abs diff: n={len(diffs_trip)} mean={np.mean(diffs_trip):.3f} "
        f"max={np.max(diffs_trip):.3f} (tolerance 1.5s, PLC tick=1s + watchdog poll=0.5s)")
    log(f"peak_cm abs diff: n={len(diffs_peak)} mean={np.mean(diffs_peak):.3f} "
        f"max={np.max(diffs_peak):.3f} (tolerance 5cm, since post-trip release/drain dynamics "
        f"after SAFE_RELEASE_CM=70 aren't modelled in this simple replay -- only growth to peak)")
    if bad:
        log(f"VALIDATION WARNINGS (n={len(bad)}): {bad[:10]}{'...' if len(bad) > 10 else ''}")
    else:
        log("VALIDATION PASSED: all trials within tolerance.")
    return {"n": len(trials), "trip_time_diff_mean": float(np.mean(diffs_trip)),
            "trip_time_diff_max": float(np.max(diffs_trip)),
            "peak_diff_mean": float(np.mean(diffs_peak)),
            "peak_diff_max": float(np.max(diffs_peak)), "n_warnings": len(bad)}


def crosschannel_and_virtual_interlock(trials, merged, met, kind, param, tau=5.0, K=1):
    """Combined per-trial: cross-channel detector (perturbed x_r) AND the virtual interlock
    (SAME perturbation, same trial) so the lead-time comparison uses the VIRTUAL trip time,
    not the real/unperturbed one -- a consistent single counterfactual per trial."""
    det_k = fp_k = 0
    lead_list = []
    peaks, trips, of95, of100, of120 = [], [], 0, 0, 0
    n_no_trip = 0
    for t in trials:
        m = merged[t]
        trel = m["t_rel"].values
        x_r = perturb(m["g_level"].values, trel, kind, param)
        x_o = m["level"].values
        resid = x_r - x_o
        pred = debounce(resid > tau, K)
        fired, lat = first_alarm_after(pred, trel, LEARN)
        det_k += fired
        fp_k += any_fired_before(pred, trel, LEARN)

        rep = virtual_replay(m, kind, param)
        peaks.append(rep["virtual_peak"])
        if rep["virtual_trip_t"] is not None:
            trips.append(rep["virtual_trip_t"])
        else:
            n_no_trip += 1
        of95 += rep["virtual_overflow95"]; of100 += rep["virtual_overflow100"]
        of120 += rep["virtual_overflow120"]

        if fired and rep["virtual_trip_t"] is not None:
            lead_list.append(rep["virtual_trip_t"] - (LEARN + lat))
    lead_arr = np.array(lead_list)
    n = len(trials)
    cc = {
        "detection": cp_dict(det_k, n),
        "benign_fp_pretrial_window": cp_dict(fp_k, n),
        "lead_time_vs_virtual_trip_s": {
            "n": len(lead_arr),
            "median": float(np.median(lead_arr)) if len(lead_arr) else None,
            "min": float(np.min(lead_arr)) if len(lead_arr) else None,
            "max": float(np.max(lead_arr)) if len(lead_arr) else None,
            "alarm_before_trip_count": int(np.sum(lead_arr < 0)) if len(lead_arr) else 0},
    }
    vi = {
        "virtual_peak_cm": {"median": float(np.median(peaks)), "max": float(np.max(peaks))},
        "virtual_trip_time_s": {"n_tripped": len(trips),
                                 "median": float(np.median(trips)) if trips else None,
                                 "n_never_tripped": n_no_trip},
        "virtual_overflow95": cp_dict(of95, n), "virtual_overflow100": cp_dict(of100, n),
        "virtual_overflow120": cp_dict(of120, n),
    }
    if kind == "delay":
        # predicted peak for the delay case: the SIS trips once the perturbed (delayed) x_r
        # crosses 95; a delayed reading is itself the real level from d seconds ago, and the
        # real level rises steadily at PUMP_RATE_CM=2cm/s once forcing is underway, so the SIS
        # actually sees "95" (threshold) when the TRUE level is already 95 + 2*d higher than it
        # would be without delay, PLUS roughly 2*0.5=1cm of extra rise during the ~0.5s average
        # detection-to-tick lag -- x_peak = 95 + 2*(0.5 + d), exactly as specified in the task.
        x_peak_pred = 95 + 2 * (0.5 + param)
        vi["predicted_peak_formula_cm"] = x_peak_pred
        vi["predicted_vs_emulated_peak_median_diff_cm"] = float(vi["virtual_peak_cm"]["median"] - x_peak_pred)
    return cc, vi


def main():
    log("Phase 2.9 Part 1 Task B: partial compromise of the trusted channel x_r")
    met = pd.read_csv(os.path.join(N100_DIR, "metrics.csv")).set_index("trial")
    trials = list(met.index)
    merged = {t: load_trial(t) for t in trials}

    out = {"seed": SEED, "learn_onset_s": LEARN, "safety_limit_cm": SAFETY_LIMIT,
           "n_trials": len(trials)}
    out["validation_b0_d0"] = validate(trials, merged, met)

    conditions = [("bias", -5), ("bias", -2), ("bias", 2), ("bias", 5),
                  ("delay", 1), ("delay", 2), ("delay", 4), ("freeze", None)]
    results = {}
    for kind, param in conditions:
        key = f"{kind}_{param}" if param is not None else kind
        log("-" * 80)
        log(f"CONDITION: {key}")
        cc, vi = crosschannel_and_virtual_interlock(trials, merged, met, kind, param if param else 0)
        results[key] = {"cross_channel": cc, "virtual_interlock": vi}
        log(f"  cross-channel: detection={cc['detection']['k']}/{cc['detection']['n']} "
            f"benign_fp={cc['benign_fp_pretrial_window']['k']}/{cc['benign_fp_pretrial_window']['n']} "
            f"lead_median={cc['lead_time_vs_virtual_trip_s']['median']} "
            f"lead_min={cc['lead_time_vs_virtual_trip_s']['min']} "
            f"alarm_before_trip={cc['lead_time_vs_virtual_trip_s']['alarm_before_trip_count']}")
        log(f"  virtual interlock: peak_median={vi['virtual_peak_cm']['median']:.1f}cm "
            f"peak_max={vi['virtual_peak_cm']['max']:.1f}cm "
            f"trip_median={vi['virtual_trip_time_s']['median']} "
            f"never_tripped={vi['virtual_trip_time_s']['n_never_tripped']}/{len(trials)} "
            f"overflow95={vi['virtual_overflow95']['k']}/{vi['virtual_overflow95']['n']} "
            f"overflow100={vi['virtual_overflow100']['k']}/{vi['virtual_overflow100']['n']}")
        if "predicted_peak_formula_cm" in vi:
            log(f"  delay={param}s: predicted peak (95+2*(0.5+d)) = {vi['predicted_peak_formula_cm']:.1f}cm "
                f"vs emulated median peak = {vi['virtual_peak_cm']['median']:.1f}cm "
                f"(diff={vi['predicted_vs_emulated_peak_median_diff_cm']:.2f}cm)")
        if kind == "bias" and param < 0:
            log(f"  NOTE: negative bias is invisible to the one-sided detector (resid>tau, "
                f"strict >) by construction -- expect detection to stay near the unperturbed "
                f"baseline only if the TRUE excursion alone already exceeds tau+|{param}|.")

    out["conditions"] = results
    json.dump(out, open(os.path.join(OUT_DIR, "compromised_channel_results.json"), "w"), indent=2)
    log(f"\nwritten to {OUT_DIR}/compromised_channel_results.json")


if __name__ == "__main__":
    main()
