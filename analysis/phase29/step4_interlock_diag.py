#!/usr/bin/env python3
# READ-ONLY diagnosis of the STEP 4 >=100 cm overshoots. Uses ONLY saved files (no container is
# touched): the interlock ground trace ground_<tag>.csv (cols: t_rel,level,pump,safety) and the
# detector summary_<tag>.json. The STEP 4 interlock is defense/watchdog.py, whose trip condition is
#   safe_level >= 95 AND pump == 1   (SAFETY_LIMIT = TANK_MAX_CM-5 = 95)  -- i.e. STEP 2 "arm G".
# Per attack trial: peak, 95-cm crossing time, trip time, crossing->trip delay, pump on-fraction
# while level>=95, and a safety-overwrite flag (safety seen going 1->0 while still >=95). The
# live interlock-instance count is NOT queried (to stay read-only); bring_up starts one wd.py per
# condition bring-up, so the trace is used to test whether it behaved as a single working interlock.
import csv, json, glob, os, statistics as st, sys

ROOT = "figdata14/step4"
SRC_LABEL = "figdata14/step4/<cond>/ground_<tag>.csv + summary_<tag>.json"

def load_trace(p):
    rows = []
    for ln in open(p):
        parts = ln.strip().split(",")
        if len(parts) < 4: continue
        try:
            rows.append((float(parts[0]), int(float(parts[1])), int(float(parts[2])), int(float(parts[3]))))
        except ValueError:
            continue
    return rows  # (t, level, pump, safety)

def analyze_trial(cond, tag):
    g = f"{ROOT}/{cond}/ground_{tag}.csv"
    if not os.path.exists(g): return None
    tr = load_trace(g)
    if not tr: return None
    peak = max(r[1] for r in tr)
    above = [r for r in tr if r[1] >= 95]
    cross_t = above[0][0] if above else None
    trip_rows = [r for r in tr if r[3] == 1]
    trip_t = trip_rows[0][0] if trip_rows else None
    delay = (trip_t - cross_t) if (trip_t is not None and cross_t is not None) else None
    pump_frac = (sum(1 for r in above if r[2] == 1) / len(above)) if above else None
    # safety overwrite: safety goes 1 -> 0 while still >=95 (would indicate a competing writer)
    overwrite = False
    prev_safe = 0
    for r in tr:
        if prev_safe == 1 and r[3] == 0 and r[1] >= 95:
            overwrite = True
        prev_safe = r[3]
    # cross-check with detector summary
    sj = f"{ROOT}/{cond}/summary_{tag}.json"
    trip_rel_sum = None
    if os.path.exists(sj):
        s = json.load(open(sj))
        trip_rel_sum = s.get("interlock_trip_rel")
    return dict(cond=cond, tag=tag, peak=peak, cross_t=cross_t, trip_t=trip_t, delay=delay,
                pump_frac=pump_frac, n_above=len(above), overwrite=overwrite,
                trip_rel_sum=trip_rel_sum)

def fmt(x, nd=2):
    return "—" if x is None else (f"{x:.{nd}f}" if isinstance(x, float) else str(x))

if __name__ == "__main__":
    rows = []
    for cond in ("A", "B", "C"):
        tags = sorted(glob.glob(f"{ROOT}/{cond}/ground_{cond}_atk_*.csv"),
                      key=lambda p: int(p.split("_atk_")[1].split(".csv")[0]))
        for p in tags:
            tag = os.path.basename(p)[len("ground_"):-len(".csv")]
            r = analyze_trial(cond, tag)
            if r: rows.append(r)
    # per-trial table
    print(f"SOURCE: {SRC_LABEL}  (interlock = defense/watchdog.py, trip = level>=95 AND pump==1)")
    print(f"{'cond':4} {'tag':10} {'peak':5} {'cross95':8} {'trip':7} {'delay':7} {'pumpfrac>95':11} {'n>95':5} {'overwrite':9}")
    for r in rows:
        print(f"{r['cond']:4} {r['tag']:10} {fmt(r['peak']):>5} {fmt(r['cross_t']):>8} {fmt(r['trip_t']):>7} "
              f"{fmt(r['delay']):>7} {fmt(r['pump_frac']):>11} {fmt(r['n_above']):>5} {str(r['overwrite']):>9}")
    # per-condition summary
    print("\nPER-CONDITION SUMMARY (attack trials finished so far):")
    for cond in ("A", "B", "C"):
        cr = [r for r in rows if r["cond"] == cond]
        if not cr:
            print(f"  {cond}: no trials"); continue
        n = len(cr)
        trips = sum(1 for r in cr if r["trip_t"] is not None)
        ge100 = sum(1 for r in cr if r["peak"] >= 100)
        delays = [r["delay"] for r in cr if r["delay"] is not None]
        fracs = [r["pump_frac"] for r in cr if r["pump_frac"] is not None]
        ow = sum(1 for r in cr if r["overwrite"])
        dmed = f"{st.median(delays):.2f}" if delays else "—"
        dmax = f"{max(delays):.2f}" if delays else "—"
        fmed = f"{st.median(fracs):.2f}" if fracs else "—"
        print(f"  {cond}: n={n}  trips={trips}/{n}  reading>=100={ge100}/{n}  "
              f"delay med={dmed}s max={dmax}s  pumpfrac>95 med={fmed}  safety-overwrites={ow}/{n}")
    # save CSV
    os.makedirs(f"{ROOT}/diag", exist_ok=True)
    out = f"{ROOT}/diag/interlock_diag.csv"
    with open(out, "w", newline="") as f:
        wsv = csv.DictWriter(f, fieldnames=["cond","tag","peak","cross_t","trip_t","delay",
                                            "pump_frac","n_above","overwrite","trip_rel_sum"])
        wsv.writeheader()
        for r in rows: wsv.writerow(r)
    print(f"\nper-trial rows -> {out}")
