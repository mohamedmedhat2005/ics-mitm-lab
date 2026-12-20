#!/usr/bin/env python3
"""
Phase 2.7 step 5 soak analysis (robust to partial/interrupted data).
Reads figdata13/soak/{soak_monitor.csv, soak_recovery.csv, hmiview_soak_*.csv, ground_soak_*.csv}.
Reports: benign duration, liveness false-alarms/hour, watchdog false-trips/hour, RAM growth,
per-container CPU, restart recovery time, deployed-XGBoost & cross-channel false-alarms/hour on the
benign telemetry (offline scoring; LIVE scoring is step 3, deferred), and per-chunk ML alarm rate
(drift). Writes figdata13/soak/soak_results.log and figdata13/soak/CHECKIN_step5.md.
Run with the xgboost venv python.
"""
import os, glob, json, importlib.util
import numpy as np, pandas as pd

OUT = "figdata13/soak"
LOGP = os.path.join(OUT, "soak_results.log"); LOG = open(LOGP, "w")
MD = os.path.join(OUT, "CHECKIN_step5.md")
def log(*a):
    s = " ".join(str(x) for x in a); print(s); LOG.write(s + "\n")

_here = "analysis/phase27"
def _load(mod, fn):
    s = importlib.util.spec_from_file_location(mod, os.path.join(_here, fn))
    m = importlib.util.module_from_spec(s); s.loader.exec_module(m); return m
el = _load("el", "eval_light.py"); e2 = _load("e2", "eval_light2.py")
FEAT = el.FEAT_FULL
DEPLOY = {"n_estimators": 300, "max_depth": 2, "learning_rate": 0.1, "subsample": 0.8,
          "colsample_bytree": 0.8, "min_child_weight": 1, "reg_lambda": 1.0}
TAU = 5.0

log("Phase 2.7 step 5: SCALED SOAK analysis")
log("=" * 70)

# ---- monitor ----
mon_f = os.path.join(OUT, "soak_monitor.csv")
dur_h = liveness_fa = wd_ft = None
md_lines = ["# CHECK-IN step 5 — scaled soak (benign, unattended)\n"]
if os.path.exists(mon_f) and os.path.getsize(mon_f) > 0:
    m = pd.read_csv(mon_f)
    el_s = m["elapsed_s"].astype(float)
    dur_h = (el_s.max() - el_s.min()) / 3600.0 if len(el_s) > 1 else 0.0
    liveness_fa = int(pd.to_numeric(m["liveness_alarms"], errors="coerce").max())
    wd_ft = int(pd.to_numeric(m["watchdog_trips"], errors="coerce").max())
    avail = pd.to_numeric(m["avail_mb"], errors="coerce").dropna()
    ram_first, ram_last = (avail.iloc[0], avail.iloc[-1]) if len(avail) else (None, None)
    ram_slope = ((ram_last - ram_first) / dur_h) if (dur_h and ram_first is not None and dur_h > 0) else None
    log(f"duration: {dur_h:.2f} h over {len(m)} monitor samples")
    log(f"liveness false alarms: {liveness_fa}  ({liveness_fa/dur_h:.2f}/h)" if dur_h else f"liveness FA {liveness_fa}")
    log(f"watchdog false trips : {wd_ft}  ({wd_ft/dur_h:.2f}/h)" if dur_h else f"watchdog FT {wd_ft}")
    log(f"RAM available: first {ram_first} MB, last {ram_last} MB, slope {ram_slope:+.1f} MB/h"
        if ram_slope is not None else "RAM: n/a")
    for c, nm in [("plc", "plc"), ("hmi", "hmi"), ("ids", "ids")]:
        cc = pd.to_numeric(m[f"{nm}_cpu"], errors="coerce").dropna()
        if len(cc): log(f"  {nm} CPU%: mean {cc.mean():.1f} max {cc.max():.1f}")
    # phase breakdown
    if "phase" in m:
        for ph in m["phase"].dropna().unique():
            sub = m[m["phase"] == ph]
            log(f"  phase '{ph}': {len(sub)} samples")
else:
    log("NO monitor data (soak_monitor.csv missing/empty).")

# ---- recovery ----
rec_f = os.path.join(OUT, "soak_recovery.csv")
recovery = None
if os.path.exists(rec_f):
    for line in open(rec_f):
        if "recovery" in line:
            recovery = float(line.strip().split(",")[1]); log(f"restart recovery: {recovery:.2f} s")

# ---- offline detector FP on benign chunks ----
log("\nOffline detector false-alarms on benign telemetry (deployed XGBoost @5% FP, cross-channel TAU=5):")
hvs = sorted(glob.glob(os.path.join(OUT, "hmiview_soak_*.csv")))
ml_fa_k1 = ml_fa_k2 = xc_fa = total_benign_rows = 0
per_chunk = []
cal = thr = None
if hvs:
    # build deployed XGBoost once
    train = el.load_split("figdata12/train")
    core_m, val_m, _ = el.stratified_core_val(train, FEAT)
    Xc, yc = train[FEAT].values[core_m], train["label"].values[core_m]
    Xv, yv = train[FEAT].values[val_m], train["label"].values[val_m]
    cal, kind, _ = e2.calibrate("XGBoost", DEPLOY, Xc, yc, Xv, yv)
    thr = e2.threshold_at_fp(cal.proba(Xv)[yv == 0], 0.05)
    gnames = ["t_rel", "g_level", "g_pump", "g_safety"]
    for hv in hvs:
        ck = os.path.basename(hv).replace("hmiview_soak_", "").replace(".csv", "")
        try:
            df = pd.read_csv(hv)
        except Exception:
            continue
        if df.empty or "level" not in df:
            continue
        df["recording"] = f"soak_{ck}"
        df = el.engineer(df)
        if df.empty:
            continue
        proba = cal.proba(df[FEAT].values)
        pred = (proba >= thr).astype(int)
        # K=2 debounce
        run = 0; deb = np.zeros_like(pred)
        for i in range(len(pred)):
            run = run + 1 if pred[i] == 1 else 0
            deb[i] = 1 if run >= 2 else 0
        a1, a2 = int(pred.sum()), int(deb.sum())
        ml_fa_k1 += a1; ml_fa_k2 += a2; total_benign_rows += len(df)
        # cross-channel on paired ground chunk
        xc_a = None
        gf = os.path.join(OUT, f"ground_soak_{ck}.csv")
        if os.path.exists(gf):
            try:
                gr = pd.read_csv(gf, header=None, names=gnames)
                mm = pd.merge_asof(df.sort_values("t_rel"), gr.sort_values("t_rel"),
                                   on="t_rel", direction="nearest", tolerance=1.0)
                resid = (mm["g_level"] - mm["level"]).values
                xc_a = int(np.nansum(resid > TAU)); xc_fa += xc_a
            except Exception:
                pass
        per_chunk.append((ck, len(df), a1, a2, xc_a))
    bh = total_benign_rows / 3600.0  # rows at 1 Hz => seconds => hours
    log(f"  benign rows scored: {total_benign_rows} (~{bh:.2f} h at 1 Hz)")
    if bh > 0:
        log(f"  deployed XGBoost false alarms: K1 {ml_fa_k1} ({ml_fa_k1/bh:.1f}/h), "
            f"K2 {ml_fa_k2} ({ml_fa_k2/bh:.1f}/h)")
        log(f"  cross-channel false alarms  : {xc_fa} ({xc_fa/bh:.1f}/h)")
    log("  per-chunk (chunk, rows, ml_K1, ml_K2, xc):")
    for ck, n, a1, a2, xc in per_chunk:
        log(f"    chunk {ck}: rows {n}  ml_K1 {a1}  ml_K2 {a2}  xc {xc}")
else:
    log("  NO benign telemetry chunks found.")

# ---- CHECKIN md ----
md_lines.append(f"- duration: **{dur_h:.2f} h**" if dur_h else "- duration: n/a")
if dur_h:
    md_lines.append(f"- liveness false alarms: **{liveness_fa}** ({liveness_fa/dur_h:.2f}/h)")
    md_lines.append(f"- watchdog false trips: **{wd_ft}** ({wd_ft/dur_h:.2f}/h)")
if recovery is not None:
    md_lines.append(f"- liveness restart recovery: **{recovery:.2f} s**")
if hvs and total_benign_rows:
    bh = total_benign_rows / 3600.0
    md_lines.append(f"- deployed XGBoost benign false alarms: **{ml_fa_k1}** K1 ({ml_fa_k1/bh:.1f}/h), {ml_fa_k2} K2")
    md_lines.append(f"- cross-channel benign false alarms: **{xc_fa}** ({xc_fa/bh:.1f}/h)")
md_lines.append(f"\nsource: figdata13/soak/soak_results.log (+ soak_monitor.csv). Keep all negatives.")
open(MD, "w").write("\n".join(md_lines) + "\n")
log(f"\nwritten: {LOGP} and {MD}")
LOG.close()
