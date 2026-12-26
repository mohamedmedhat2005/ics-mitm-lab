#!/usr/bin/env python3
# Aggregate the full-stack campaign metrics. No hand-typed numbers: everything from metrics.csv
# and the per-trial cpu_*.txt files. Clopper-Pearson (exact binomial) CIs via scipy.stats.beta.
import csv, glob, os, statistics as st
from scipy.stats import beta

ROOT = "/home/test/ics-mitm-lab/figdata14/fullstack"
CSV = os.path.join(ROOT, "metrics.csv")

def cp_ci(k, n, alpha=0.05):
    lo = 0.0 if k == 0 else beta.ppf(alpha/2, k, n-k+1)
    hi = 1.0 if k == n else beta.ppf(1-alpha/2, k+1, n-k)
    return lo, hi

def fnum(x):
    try: return float(x)
    except: return None

rows = {"B": [], "N": [], "H": []}
with open(CSV) as f:
    for r in csv.DictReader(f):
        rows[r["arm"]].append(r)

def rate(k, n):
    lo, hi = cp_ci(k, n)
    return f"{k}/{n} = {100*k/n:5.1f}%  (95% CP: {100*lo:4.1f}-{100*hi:5.1f}%)"

# ---- per-container CPU from cpu_<tag>.txt ----
def cpu_for(arm):
    cats = {"plc": [], "hmi": [], "ids": [], "attacker": []}
    for fn in glob.glob(os.path.join(ROOT, arm, f"cpu_{arm}_*.txt")):
        for line in open(fn):
            p = line.split()
            if len(p) < 2: continue
            name, perc = p[0], p[-1].rstrip("%")
            v = fnum(perc)
            if v is None: continue
            for c in cats:
                if c in name: cats[c].append(v)
    return cats

for arm in ("B", "N", "H"):
    rs = rows[arm]
    n = len(rs)
    peak = [fnum(r["peak_cm"]) for r in rs]
    trip = [int(r["interlock_tripped"]) for r in rs]
    xc = [int(r["xc_alarmed"]) for r in rs]
    xgb = [r["xgb_first_alarm_rel"] not in ("None", "", None) for r in rs]
    o100 = [int(r["overflow100"]) for r in rs]
    o95 = [int(r["overflow95"]) for r in rs]
    lat = [fnum(r["read_latency_ms"]) for r in rs if fnum(r["read_latency_ms"]) is not None]
    dpi = [int(r["dpi_blocked"]) for r in rs]
    aarp = [int(r["antiarp_alarms"]) for r in rs]
    liv = [int(r["liveness_alarms"]) for r in rs]
    warn = [fnum(r["warning_time_s"]) for r in rs if fnum(r["warning_time_s"]) is not None]

    print(f"\n################## ARM {arm}  (n={n}) ##################")
    print(f"  peak_cm:         min={min(peak):.0f} med={st.median(peak):.0f} max={max(peak):.0f}")
    print(f"  reached >=95cm:  {rate(sum(o95), n)}")
    print(f"  interlock trip:  {rate(sum(trip), n)}")
    print(f"  overflow >=100:  {rate(sum(o100), n)}")
    print(f"  overflow CONTAINED (<100): {rate(n - sum(o100), n)}")
    print(f"  cross-channel alarm (xc): {rate(sum(xc), n)}")
    print(f"  XGBoost alarm:            {rate(sum(xgb), n)}")
    print(f"  anti-ARP alarm (>=1):     {rate(sum(1 for a in aarp if a>=1), n)}   (sum alarms={sum(aarp)})")
    print(f"  liveness alarm (>=1):     {rate(sum(1 for a in liv if a>=1), n)}")
    print(f"  DPI pump-on rejections:   sum={sum(dpi)}  per-trial min={min(dpi)} med={st.median(dpi):.0f} max={max(dpi)}  (trials with >=1: {sum(1 for d in dpi if d>=1)}/{n})")
    if lat:
        print(f"  chain read latency ms:    mean={st.mean(lat):.2f} med={st.median(lat):.2f} min={min(lat):.2f} max={max(lat):.2f}")
    if warn and arm == "H":
        ws = sorted(warn)
        q1 = ws[len(ws)//4]; q3 = ws[(3*len(ws))//4]
        print(f"  warning_time s (n={len(warn)}, single detector clock): min={min(ws):.2f} Q1={q1:.2f} med={st.median(ws):.2f} Q3={q3:.2f} max={max(ws):.2f} mean={st.mean(ws):.2f}")
    # per-container CPU
    cats = cpu_for(arm)
    cpu_str = "  per-container CPU% (mean/max over trials): "
    for c in ("plc","hmi","ids","attacker"):
        v = cats[c]
        cpu_str += f"{c}={st.mean(v):.1f}/{max(v):.1f} " if v else f"{c}=NA "
    print(cpu_str)
    # anomaly flags (kept in counts)
    not95 = [r["trial"] for r,p in zip(rs,o95) if p==0]
    notrip = [r["trial"] for r,tp in zip(rs,trip) if tp==0]
    overf = [r["trial"] for r,o in zip(rs,o100) if o==1]
    print(f"  FLAGS: not>=95 trials={not95}  no-trip trials={notrip}  overflowed trials={overf}")

# ---- initial-condition independence: setpoint + initial-level spread, no carryover ----
print("\n################## INITIAL-CONDITION INDEPENDENCE ##################")
has_init = all("init_target" in r for a in ("B","N","H") for r in rows[a]) and \
           all(rows[a] for a in ("B","N","H"))
for arm in ("B", "N", "H"):
    rs = sorted(rows[arm], key=lambda r: int(r["trial"]))
    sp = [fnum(r["setpoint"]) for r in rs]
    start = [fnum(r["start_cm"]) for r in rs if fnum(r["start_cm"]) is not None]
    it = [fnum(r.get("init_target")) for r in rs if fnum(r.get("init_target")) is not None]
    peak = [fnum(r["peak_cm"]) for r in rs]
    print(f"\n  ARM {arm} (n={len(rs)}):")
    print(f"    setpoint:      min={min(sp):.0f} med={st.median(sp):.0f} max={max(sp):.0f}  distinct={len(set(sp))}")
    if it:
        print(f"    init_target:   min={min(it):.0f} med={st.median(it):.0f} max={max(it):.0f}  distinct={len(set(it))}")
    if start:
        print(f"    start_cm(ach): min={min(start):.0f} med={st.median(start):.0f} max={max(start):.0f}")
    # achieved vs target error
    if it and start and len(it) == len(start):
        err = [abs(a - b) for a, b in zip(start, it)]
        print(f"    |start_cm - init_target|: max={max(err):.0f} mean={st.mean(err):.1f}  (reset accuracy)")
    # carryover check: does this trial's start equal the PREVIOUS trial's peak? (should NOT)
    carry = 0
    for i in range(1, len(rs)):
        s = fnum(rs[i]["start_cm"]); pprev = fnum(rs[i-1]["peak_cm"])
        if s is not None and pprev is not None and abs(s - pprev) <= 1:
            carry += 1
    print(f"    consecutive trials where start_cm ~= previous peak (carryover): {carry}/{len(rs)-1}")

# ---- benign XGBoost diagnostic (B, N): per-trial max proba + first crossing of 0.6335 ----
THR = 0.6335
LEARN = 8.0
def ticks_rows(path):
    with open(path) as f:
        rd = csv.DictReader(f)
        return list(rd)
print("\n################## BENIGN XGBoost DIAGNOSTIC (per trial) ##################")
print("  threshold=0.6335  onset(LEARN)=8.0s   phase: 'learn' if op_t_rel<8 else 'post'")
for arm in ("B", "N"):
    maxs = []
    cross_phase = {"learn": 0, "post": 0}
    lines = []
    for t in range(1, 31):
        p = os.path.join(ROOT, arm, f"ticks_{arm}_{t}.csv")
        if not os.path.exists(p):
            continue
        rs = ticks_rows(p)
        probs = [(fnum(r["op_t_rel"]), fnum(r["proba_xgb"])) for r in rs if fnum(r.get("proba_xgb")) is not None]
        if not probs:
            continue
        mx = max(pr for _, pr in probs)
        maxs.append(mx)
        cross = next(((tt, pr) for tt, pr in probs if pr >= THR), None)
        if cross:
            ph = "learn" if cross[0] < LEARN else "post"
            cross_phase[ph] += 1
            lines.append(f"    {arm}_{t:<2d} max={mx:.4f} FIRST-CROSS t={cross[0]:.1f}s ({ph})")
        else:
            lines.append(f"    {arm}_{t:<2d} max={mx:.4f} (no cross)")
    maxs.sort()
    print(f"\n  ARM {arm}: max-proba over {len(maxs)} trials -> "
          f"min={maxs[0]:.4f} med={maxs[len(maxs)//2]:.4f} max={maxs[-1]:.4f}; "
          f"trials crossing 0.6335 = {sum(cross_phase.values())}/{len(maxs)} "
          f"(learn-phase={cross_phase['learn']}, post-phase={cross_phase['post']})")
    for ln in lines:
        print(ln)

# ---- combined benign (B+N) false alarms ----
print("\n################## BENIGN FALSE ALARMS (B + N) ##################")
for label, arms in (("B only",["B"]), ("N only",["N"]), ("B+N pooled",["B","N"])):
    rs = [r for a in arms for r in rows[a]]
    n = len(rs)
    kxc = sum(int(r["xc_alarmed"]) for r in rs)
    kxg = sum(1 for r in rs if r["xgb_first_alarm_rel"] not in ("None","",None))
    print(f"  {label:12s} (n={n}): cross-channel FP {rate(kxc,n)}")
    print(f"  {label:12s} (n={n}): XGBoost      FP {rate(kxg,n)}")
