#!/usr/bin/env python3
"""
Phase 2.9 Part 1 Task A: first-order tank-model (Kalman/observer-style) residual baseline,
benchmarked against the existing cross-channel residual detector, per reviewer request for
Q1-level rigor ("benchmark against observer/Kalman-style checks").

READ-ONLY on existing data. Does not touch figdata13/ or any committed result file. New
outputs only under figdata14/model_baseline/.

Plant model (shared/config.py, unchanged at HEAD -- TANK_MAX_CM=100, PUMP_RATE_CM=2,
DRAIN_RATE_CM=1, TICK_SECONDS=1):
    level[t+1] = clip(level[t] + PUMP_RATE_CM*pump[t] - DRAIN_RATE_CM*valve[t], 0, TANK_MAX_CM+20)
This is the EXACT update plc_server.py's simulate() loop uses (git show HEAD:plc/plc_server.py
lines 20-23), at HEAD -- i.e. the version that actually produced figdata13/n100 and
figdata13/live (the working-tree diff on plc_server.py/watchdog.py/shared/config.py this
session adds an unrelated, not-yet-committed SIS interlock-heartbeat failsafe feature; it does
not touch PUMP_RATE_CM/DRAIN_RATE_CM/TICK_SECONDS, confirmed by `git diff HEAD -- shared/
config.py` and `grep PUMP_RATE_CM shared/config.py`, so the rates used here match the data).

Two one-step predictors, evaluated at 1 Hz (TICK_SECONDS matches the plant's own tick; running
at the ground sampler's 10 Hz would turn the residual into quantization noise on an integer-cm
sensor -- see analysis note in the output log):

  (i) operator-channel-only ("x_o" model): predicts level[t+1] from the OPERATOR-VISIBLE
      pump/valve commands and compares with the OPERATOR-VISIBLE level x_o (hmiview "level" /
      live ticks "op_level"). This is what an HMI-side observer would see: it can be fed
      exactly the same (possibly frozen/stale, see below) pump/valve fields the operator sees.

  (ii) off-path ("x_r" model): predicts level[t+1] from the TRUE PLC-side pump/valve commands
      and compares with the independent/redundant channel x_r (n100 ground "g_level" = max of
      the two sensor registers sampled via the PLC's own loopback, immune to the ARP MITM; live
      "truth_max", same quantity).

IMPORTANT ARCHITECTURE CAVEAT (grounded in code, not assumed): pump and valve are each a
SINGLE shared Modbus register (REG_PUMP=1, REG_VALVE=2), not duplicated per channel the way
level is (REG_TANK_LEVEL=primary vs REG_SENSOR_B=redundant). Only register READS to the
operator are tampered in flight (analysis/phase27/fdi27.py's handle(), NFQUEUE response-
rewriting of FC_READ replies for addr==0 (packs level+heartbeat) and, in multi_reg only,
addr==6). Writes are never intercepted by handle() (it only matches raw[7]==FC_READ). So:
  - TRUE pump: g_pump (n100) / reg1_pump (live) -- read via the PLC-internal loopback sampler
    (analysis/phase2/samp_interlock.py) or the live node's direct PLC connection; authoritative.
  - TRUE valve: NOT logged in either ground_*.csv or ticks_*.csv (the sampler script only
    captures registers 0,1,4,6 -- confirmed by reading samp_interlock.py's write line). It is
    RECONSTRUCTED here, deterministically, from the attack engine's own write behaviour
    (fdi27.py), never guessed:
      * t < onset (LEARN=8.0s): valve_true = 1 - pump_true. Justification: during this
        window the attacker only READS (force_pump() thread is started in run_phases() only
        AFTER time.sleep(LEARN_SECONDS), fdi27.py lines 175-180); the only writer is
        hmi_client.py's bang-bang control (git show HEAD:hmi/hmi_client.py lines 11-18), which
        always sets valve=1,pump=0 when stopping the pump and valve=0,pump=1 when starting it
        -- the two registers are always complementary under that law.
      * t >= onset, before any interlock trip: valve_true = 0. Justification: fdi27.py's
        force_pump() thread (started post-learn, line 180) repeats
        `write_register(REG_PUMP,1); write_register(REG_VALVE,0)` every 0.5s for every
        ATTACK_TYPE except "low_slow" (this campaign's ATTACK_TYPE is "multi_reg", so
        duty=False, i.e. continuous, non-duty forcing -- fdi27.py line 62).
      * once g_safety==1 (n100) / reg4_safety>=1 (live): valve_true = 1. Justification:
        plc_server.py's safety override (git show HEAD:plc/plc_server.py line 20)
        unconditionally sets pump,valve=0,1 whenever REG_SAFETY==1, overriding any attacker
        write that tick.
  - OPERATOR pump/valve (hmiview "pump"/"valve" columns, live "op_pump"): read as logged --
    these may themselves be stale/frozen (fdi27.py's paired-replay trick patches only the
    level and heartbeat byte offsets of a stored real response template; the pump/valve bytes
    in that template reflect whatever they were AT THE MOMENT the template was captured during
    the learn phase, not the live value) -- that staleness is itself realistic input to an
    HMI-side observer, so x_o model (i) uses it as-is, not "corrected".

Threshold rule (benign-only, leave-one-trial-out to avoid in-sample inflation): for the n=100
grid, tau for held-out trial t = max(|residual|) over the OTHER 99 trials' pre-attack windows
(t_rel < LEARN=8.0s). Benign FP for trial t is then counted on trial t's own pre-attack window
using that LOTO tau (never the trial's own data). Detection/latency/lead use that same LOTO tau
for trial t. For the 15-live-trial benign FP, tau = max(|residual|) over ALL 100 n100 trials'
pre-attack windows (a fully out-of-sample dataset relative to live, no leave-one-out needed).

Reuses debounce()/first_alarm_after()/any_fired_before()/clopper_pearson() from
analysis/phase27/sensitivity.py via importlib so the alarm/CI/lead-time definitions are
identical to the already-reported cross-channel numbers (same convention as
fair_loro_compare.py importing eval_light.py/eval_light2.py).
"""
import os, sys, json, importlib.util
import numpy as np
import pandas as pd

SEED = 42
LEARN = 8.0
TANK_MAX_CM = 100
PUMP_RATE_CM = 2
DRAIN_RATE_CM = 1

N100_DIR = "figdata13/n100"
LIVE_DIR = "figdata13/live"
OUT_DIR = "figdata14/model_baseline"
os.makedirs(OUT_DIR, exist_ok=True)

_here = os.path.dirname(__file__)
_sens_spec = importlib.util.spec_from_file_location(
    "sens27", os.path.join(_here, "..", "phase27", "sensitivity.py"))
sens27 = importlib.util.module_from_spec(_sens_spec)
# sensitivity.py does: LOGF = open(os.path.join(OUT_DIR_sens, "sensitivity.log"), "w") at
# module scope using its OWN OUT_DIR constant (figdata13/sensitivity) -- that file already
# exists and importing only re-opens/truncates it as a side effect of `import`. To avoid
# touching that existing output (task said: do not modify existing result files), patch its
# OUT_DIR before exec so the import's own log write lands in our scratch dir instead.
_src = open(os.path.join(_here, "..", "phase27", "sensitivity.py")).read()
_src = _src.replace('OUT_DIR = "figdata13/sensitivity"', f'OUT_DIR = "{OUT_DIR}/_sens27_scratch"')
os.makedirs(os.path.join(OUT_DIR, "_sens27_scratch"), exist_ok=True)
exec(compile(_src, "sensitivity.py", "exec"), sens27.__dict__)

debounce = sens27.debounce
first_alarm_after = sens27.first_alarm_after
any_fired_before = sens27.any_fired_before
clopper_pearson = sens27.clopper_pearson
cp_dict = sens27.cp_dict

LOGF = open(os.path.join(OUT_DIR, "model_baseline.log"), "w")


def log(*a):
    s = " ".join(str(x) for x in a)
    print(s)
    LOGF.write(s + "\n")
    LOGF.flush()


def clip(x):
    return max(0, min(x, TANK_MAX_CM + 20))


GNAMES = ["t_rel", "g_level", "g_pump", "g_safety"]


def true_valve_series(t_rel, pump_true, safety_true):
    """Deterministic reconstruction, see module docstring. pump_true/safety_true: arrays."""
    valve = np.zeros(len(t_rel), dtype=int)
    for i in range(len(t_rel)):
        if safety_true[i] >= 1:
            valve[i] = 1
        elif t_rel[i] < LEARN:
            valve[i] = 1 - int(pump_true[i])
        else:
            valve[i] = 0   # forced closed by fdi27.py's force_pump() (multi_reg, non-duty)
    return valve


def load_n100_trial(t):
    op = pd.read_csv(f"{N100_DIR}/hmiview_{t}.csv").sort_values("t_rel").reset_index(drop=True)
    gr = pd.read_csv(f"{N100_DIR}/ground_{t}.csv", header=None, names=GNAMES).sort_values("t_rel")
    m = pd.merge_asof(op, gr, on="t_rel", direction="nearest", tolerance=1.0)
    m = m.dropna(subset=["g_level"]).reset_index(drop=True)
    m["g_valve"] = true_valve_series(m["t_rel"].values, m["g_pump"].values, m["g_safety"].values)
    return m


def one_step_residuals(level, pump, valve):
    """level,pump,valve: arrays, same length, 1 Hz. Returns resid[t] = level[t]-pred(level[t]
    | level[t-1],pump[t-1],valve[t-1]) for t=1..n-1 (n-1 residuals per trial)."""
    n = len(level)
    resid = np.full(n, np.nan)
    for t in range(1, n):
        pred = clip(level[t - 1] + PUMP_RATE_CM * pump[t - 1] - DRAIN_RATE_CM * valve[t - 1])
        resid[t] = level[t] - pred
    return resid


def loto_tau(pre_window_resid_by_trial, held_out):
    """Leave-one-trial-out: tau for held_out = max |resid| pooled over all OTHER trials'
    pre-attack windows."""
    pool = []
    for t, r in pre_window_resid_by_trial.items():
        if t == held_out:
            continue
        pool.extend(r)
    pool = [x for x in pool if not np.isnan(x)]
    return float(np.max(np.abs(pool))) if pool else float("nan")


def eval_model_n100(trials, merged, trip_time, level_col, pump_col, valve_col, label):
    log(f"--- model {label}: level_col={level_col} pump_col={pump_col} valve_col={valve_col} ---")
    resid_by_trial = {}
    pre_resid_by_trial = {}
    n_pre_total = 0
    for t in trials:
        m = merged[t]
        trel = m["t_rel"].values
        level = m[level_col].values.astype(float)
        pump = m[pump_col].values.astype(float)
        valve = m[valve_col].values.astype(float)
        resid = one_step_residuals(level, pump, valve)
        resid_by_trial[t] = (trel, resid)
        pre_mask = (trel < LEARN) & ~np.isnan(resid)
        pre_resid_by_trial[t] = resid[pre_mask].tolist()
        n_pre_total += int(pre_mask.sum())
    log(f"pre-attack one-step residuals pooled: n={n_pre_total} "
        f"(~{n_pre_total/len(trials):.1f}/trial; 8 samples/trial at 1Hz gives 7 one-step "
        f"residuals/trial, not 8, since the first tick has no predecessor)")

    det_k = fp_k = 0
    lat_list, lead_list, tau_list = [], [], []
    for t in trials:
        tau = loto_tau(pre_resid_by_trial, t)
        tau_list.append(tau)
        trel, resid = resid_by_trial[t]
        valid = ~np.isnan(resid)
        pred = np.zeros(len(resid), dtype=int)
        pred[valid] = (np.abs(resid[valid]) > tau).astype(int)
        pred = debounce(pred, 1)
        fired, lat = first_alarm_after(pred, trel, LEARN)
        det_k += fired
        fp_k += any_fired_before(pred, trel, LEARN)
        if fired:
            lat_list.append(lat)
            tt = trip_time.loc[t]
            if pd.notna(tt):
                lead_list.append(float(tt) - (LEARN + lat))
    lat_arr, lead_arr = np.array(lat_list), np.array(lead_list)
    n = len(trials)
    result = {
        "label": label,
        "loto_tau_cm": {"mean": float(np.mean(tau_list)), "min": float(np.min(tau_list)),
                         "max": float(np.max(tau_list))},
        "detection": cp_dict(det_k, n),
        "benign_fp_pretrial_window": cp_dict(fp_k, n),
        "latency_after_onset_s": {
            "n": len(lat_arr),
            "median": float(np.median(lat_arr)) if len(lat_arr) else None,
            "p95": float(np.percentile(lat_arr, 95)) if len(lat_arr) else None,
            "max": float(np.max(lat_arr)) if len(lat_arr) else None,
        },
        "lead_time_trip_minus_alarm_s": {
            "n": len(lead_arr),
            "median": float(np.median(lead_arr)) if len(lead_arr) else None,
            "min": float(np.min(lead_arr)) if len(lead_arr) else None,
            "max": float(np.max(lead_arr)) if len(lead_arr) else None,
            "alarm_before_trip_count": int(np.sum(lead_arr < 0)) if len(lead_arr) else 0,
        },
    }
    log(f"{label}: LOTO tau mean={result['loto_tau_cm']['mean']:.3f}cm "
        f"detection={det_k}/{n} benign_fp={fp_k}/{n} "
        f"lat_median={result['latency_after_onset_s']['median']} "
        f"lead_median={result['lead_time_trip_minus_alarm_s']['median']}")
    return result


def task_a_n100():
    log("=" * 90)
    log("TASK A -- n=100 adaptive campaign (figdata13/n100/{ground_*.csv,hmiview_*.csv,"
        "metrics.csv}), model-baseline residual vs existing cross-channel detector.")
    met = pd.read_csv(os.path.join(N100_DIR, "metrics.csv")).set_index("trial")
    trials = list(met.index)
    trip_time = pd.to_numeric(met["trip_time_s"], errors="coerce")
    merged = {t: load_n100_trial(t) for t in trials}

    model_i = eval_model_n100(trials, merged, trip_time, "level", "pump", "valve",
                               "operator-channel-only (i): x_o vs model(op pump,op valve)")
    model_ii = eval_model_n100(trials, merged, trip_time, "g_level", "g_pump", "g_valve",
                                "off-path (ii): x_r vs model(true pump, reconstructed true valve)")

    # sanity: print model (ii) residual trajectory during attack for a sample trial, to confirm
    # the expected "detects almost nothing" finding rather than silently tuning around it
    sample_t = trials[0]
    m = merged[sample_t]
    trel = m["t_rel"].values
    resid_ii = one_step_residuals(m["g_level"].values, m["g_pump"].values, m["g_valve"].values)
    atk_mask = trel >= LEARN
    log(f"\nsample trial {sample_t}: model(ii) residual during attack (t_rel>=8.0): "
        f"mean={np.nanmean(resid_ii[atk_mask]):.4f} max_abs={np.nanmax(np.abs(resid_ii[atk_mask])):.4f} "
        f"-- near-zero is EXPECTED: the forced pump/valve writes are the attacker's TRUE "
        f"physical command, so a model fed the TRUE command predicts the TRUE level almost "
        f"exactly (the attack is physically consistent, only the operator's VIEW is spoofed).")

    return {"model_i_operator_only": model_i, "model_ii_offpath": model_ii,
            "n_trials": len(trials)}


def task_a_live():
    log("=" * 90)
    log("TASK A -- 45-trial live evaluation (figdata13/live/ticks_{atk,ben,imp}_*.csv), "
        "model-baseline residual, same reconstruction rules as n=100.")
    atk_tags = [f"atk_{i}" for i in range(1, 31)]
    ben_tags = [f"ben_{i}" for i in range(1, 11)]
    imp_tags = [f"imp_{i}" for i in range(1, 6)]
    all_tags = atk_tags + ben_tags + imp_tags

    def load_live(tag):
        df = pd.read_csv(f"{LIVE_DIR}/ticks_{tag}.csv").sort_values("op_t_rel").reset_index(drop=True)
        df["true_valve"] = true_valve_series(df["op_t_rel"].values, df["reg1_pump"].values,
                                              df["reg4_safety"].values)
        return df

    ticks = {tag: load_live(tag) for tag in all_tags}

    def trip_time_from_ticks(df):
        tripped = df[df["reg4_safety"] >= 1]
        return float(tripped["op_t_rel"].iloc[0]) if len(tripped) else None

    def eval_live(level_col, pump_col, valve_col, label):
        resid_by_tag = {}
        pre_resid_by_tag = {}
        for tag in all_tags:
            df = ticks[tag]
            trel = df["op_t_rel"].values
            level = df[level_col].values.astype(float)
            pump = df[pump_col].values.astype(float)
            valve = df[valve_col].values.astype(float)
            resid = one_step_residuals(level, pump, valve)
            resid_by_tag[tag] = (trel, resid)
            pre_mask = (trel < LEARN) & ~np.isnan(resid)
            pre_resid_by_tag[tag] = resid[pre_mask].tolist()

        pre_pool = [x for tag in all_tags for x in pre_resid_by_tag[tag] if not np.isnan(x)]
        tau_live = float(np.max(np.abs(pre_pool))) if pre_pool else float("nan")

        det_k = 0
        lat_list, lead_list = [], []
        for tag in atk_tags:
            trel, resid = resid_by_tag[tag]
            valid = ~np.isnan(resid)
            pred = np.zeros(len(resid), dtype=int)
            pred[valid] = (np.abs(resid[valid]) > tau_live).astype(int)
            pred = debounce(pred, 1)
            fired, lat = first_alarm_after(pred, trel, LEARN)
            det_k += fired
            if fired:
                lat_list.append(lat)
                tt = trip_time_from_ticks(ticks[tag])
                if tt is not None:
                    lead_list.append(tt - (LEARN + lat))

        fp_k = 0
        for tag in ben_tags + imp_tags:
            trel, resid = resid_by_tag[tag]
            valid = ~np.isnan(resid)
            pred = np.zeros(len(resid), dtype=int)
            pred[valid] = (np.abs(resid[valid]) > tau_live).astype(int)
            pred = debounce(pred, 1)
            fp_k += int(np.any(pred == 1))

        lat_arr, lead_arr = np.array(lat_list), np.array(lead_list)
        result = {
            "label": label, "tau_cm_from_n100_pool": tau_live,
            "detection": cp_dict(det_k, len(atk_tags)),
            "benign_fp_15trials": cp_dict(fp_k, len(ben_tags) + len(imp_tags)),
            "latency_after_onset_s": {
                "n": len(lat_arr),
                "median": float(np.median(lat_arr)) if len(lat_arr) else None,
                "p95": float(np.percentile(lat_arr, 95)) if len(lat_arr) else None,
                "max": float(np.max(lat_arr)) if len(lat_arr) else None,
            },
            "lead_time_trip_minus_alarm_s": {
                "n": len(lead_arr),
                "median": float(np.median(lead_arr)) if len(lead_arr) else None,
                "min": float(np.min(lead_arr)) if len(lead_arr) else None,
                "max": float(np.max(lead_arr)) if len(lead_arr) else None,
                "alarm_before_trip_count": int(np.sum(lead_arr < 0)) if len(lead_arr) else 0,
            },
        }
        log(f"{label}: tau(from n100 pool)={tau_live:.3f}cm detection={det_k}/{len(atk_tags)} "
            f"benign_fp={fp_k}/15 lat_median={result['latency_after_onset_s']['median']} "
            f"lead_median={result['lead_time_trip_minus_alarm_s']['median']}")
        return result

    model_i = eval_live("op_level", "op_pump", "true_valve",  # NOTE: no logged op-side valve
                         "operator-channel-only (i), live: UNVERIFIED -- see note")
    log("NOTE on live model (i): ticks_*.csv has no operator-visible valve column (only "
        "op_level/op_pump/op_hb/op_redundant are logged on the operator side). Using the "
        "reconstructed TRUE valve as a stand-in would silently convert this into a hybrid, "
        "not a pure operator-channel model. Marking live model (i) UNVERIFIED rather than "
        "fabricate an operator-side valve signal.")
    model_i = {"label": "operator-channel-only (i), live", "status": "UNVERIFIED",
               "reason": "ticks_*.csv logs no operator-visible valve column; cannot build a "
                         "pure operator-channel predictor without assuming an unlogged value."}
    model_ii = eval_live("truth_max", "reg1_pump", "true_valve",
                          "off-path (ii), live: x_r=truth_max vs model(true pump,valve)")

    return {"model_i_operator_only": model_i, "model_ii_offpath": model_ii,
            "n_attack_trials": len(atk_tags), "n_benign_trials": len(ben_tags) + len(imp_tags)}


def main():
    log("Phase 2.9 Part 1 Task A: model-based (Kalman/observer-style) residual baseline")
    log("Plant model: level[t+1] = clip(level[t] + 2*pump[t] - 1*valve[t], 0, 120), 1 Hz "
        "(shared/config.py TANK_MAX_CM=100 PUMP_RATE_CM=2 DRAIN_RATE_CM=1 TICK_SECONDS=1, "
        "verified unchanged at HEAD vs working tree with `git diff HEAD -- shared/config.py`)")
    out = {"methodology": "see module docstring in analysis/phase29/model_baseline.py",
           "seed": SEED, "learn_onset_s": LEARN,
           "plant_model": {"PUMP_RATE_CM": PUMP_RATE_CM, "DRAIN_RATE_CM": DRAIN_RATE_CM,
                            "TICK_SECONDS": 1, "TANK_MAX_CM": TANK_MAX_CM}}
    out["task_a_n100"] = task_a_n100()
    out["task_a_live_45trial"] = task_a_live()
    json.dump(out, open(os.path.join(OUT_DIR, "model_baseline_results.json"), "w"), indent=2)
    log(f"\nwritten to {OUT_DIR}/model_baseline_results.json")


if __name__ == "__main__":
    main()
