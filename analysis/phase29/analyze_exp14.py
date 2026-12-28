#!/usr/bin/env python3
"""
Phase 2.9 Experiment 14 analysis (read-only on figdata14/exp14_*/metrics.csv).

Per arm: contained k/n (contained = peak_cm < 100) with a 95% Clopper-Pearson interval,
peak distribution, trip-source attribution (cc/stuck/both/limit/none), cc/stuck detection
latencies, latch_forced k/n. Then the limit-only vs combined contrast per fault (the live
two-column trust envelope) and the benign_ctrl false-latch count.

Numbers are read straight from the raw per-trial metrics.csv; no value is typed by hand.
Output: figdata14/exp14_analysis/exp14_summary.{json,log}.
"""
import os, csv, json, glob
from scipy.stats import beta

BASE = "figdata14"
OUT_DIR = os.path.join(BASE, "exp14_analysis")
os.makedirs(OUT_DIR, exist_ok=True)
LOGF = open(os.path.join(OUT_DIR, "exp14_summary.log"), "w")


def log(*a):
    s = " ".join(str(x) for x in a)
    print(s)
    LOGF.write(s + "\n")
    LOGF.flush()


def cp95(k, n):
    """Clopper-Pearson 95% interval for k/n."""
    if n == 0:
        return (None, None)
    lo = 0.0 if k == 0 else beta.ppf(0.025, k, n - k + 1)
    hi = 1.0 if k == n else beta.ppf(0.975, k + 1, n - k)
    return (round(float(lo), 4), round(float(hi), 4))


def fnum(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def median(xs):
    xs = sorted(xs)
    n = len(xs)
    if n == 0:
        return None
    return xs[n // 2] if n % 2 else (xs[n // 2 - 1] + xs[n // 2]) / 2.0


def load_arm(path):
    rows = list(csv.DictReader(open(path)))
    peaks = [fnum(r["peak_cm"]) for r in rows]
    peaks = [p for p in peaks if p is not None]
    n = len(rows)
    contained = sum(1 for p in peaks if p < 100)
    of100 = sum(1 for p in peaks if p >= 100)
    of120 = sum(1 for p in peaks if p >= 120)
    srcs = {}
    for r in rows:
        srcs[r["trip_source"]] = srcs.get(r["trip_source"], 0) + 1
    cc_lat = [fnum(r["cc_latency_s"]) for r in rows if fnum(r["cc_latency_s"]) is not None]
    stuck_lat = [fnum(r["stuck_latency_s"]) for r in rows if fnum(r["stuck_latency_s"]) is not None]
    latch_forced = sum(1 for r in rows if r["latch_forced"] not in ("0", "", "NA"))
    cc_fired = sum(1 for r in rows if r["cc_alarm"] == "1")
    stuck_fired = sum(1 for r in rows if r["stuck_alarm"] == "1")
    learned = sum(1 for r in rows if r["attacker_learned"] not in ("0", "", "NA"))
    return {
        "n": n, "peaks": peaks,
        "contained_k": contained, "contained_cp95": cp95(contained, n),
        "overflow100_k": of100, "overflow100_cp95": cp95(of100, n),
        "overflow120_k": of120,
        "peak_median": median(peaks), "peak_min": min(peaks) if peaks else None,
        "peak_max": max(peaks) if peaks else None,
        "peak_mean": round(sum(peaks) / len(peaks), 2) if peaks else None,
        "trip_source_counts": srcs,
        "cc_fired_k": cc_fired, "stuck_fired_k": stuck_fired,
        "cc_latency_median": median(cc_lat), "cc_latency_max": max(cc_lat) if cc_lat else None,
        "stuck_latency_median": median(stuck_lat), "stuck_latency_max": max(stuck_lat) if stuck_lat else None,
        "latch_forced_k": latch_forced, "attacker_learned_k": learned,
    }


def main():
    arms = {}
    for path in sorted(glob.glob(os.path.join(BASE, "exp14_*", "metrics.csv"))):
        arm = os.path.basename(os.path.dirname(path)).replace("exp14_", "")
        arms[arm] = load_arm(path)

    log("=" * 100)
    log("EXPERIMENT 14 -- LIVE combined defense under x_r compromise. Per-arm summary")
    log("(contained = peak_cm < 100; CP = Clopper-Pearson 95%)")
    log("=" * 100)
    for arm, s in arms.items():
        log(f"\n[{arm}]  n={s['n']}  attacker_learned={s['attacker_learned_k']}/{s['n']}")
        log(f"  contained (peak<100): {s['contained_k']}/{s['n']}  CP95={s['contained_cp95']}   "
            f"overflow100={s['overflow100_k']}/{s['n']} CP95={s['overflow100_cp95']}  overflow120={s['overflow120_k']}")
        log(f"  peak_cm: median={s['peak_median']} mean={s['peak_mean']} min={s['peak_min']} max={s['peak_max']}")
        log(f"  trip_source: {s['trip_source_counts']}  latch_forced={s['latch_forced_k']}/{s['n']}")
        log(f"  cc_fired={s['cc_fired_k']}/{s['n']} (lat med={s['cc_latency_median']} max={s['cc_latency_max']})  "
            f"stuck_fired={s['stuck_fired_k']}/{s['n']} (lat med={s['stuck_latency_median']} max={s['stuck_latency_max']})")

    log("\n" + "=" * 100)
    log("LIVE TWO-COLUMN TRUST ENVELOPE: limit-only vs combined, per fault (contained k/n)")
    log("=" * 100)
    faults = ["bias_-5", "delay_2s", "drift_0.5", "drift_1.0", "frozen"]
    for f in faults:
        c = arms.get(f + "_combined")
        l = arms.get(f + "_limit-only")
        cc = f"{c['contained_k']}/{c['n']} CP{c['contained_cp95']}" if c else "MISSING"
        ll = f"{l['contained_k']}/{l['n']} CP{l['contained_cp95']}" if l else "MISSING"
        cpk = f"peakmax={c['peak_max']}" if c else ""
        lpk = f"peakmax={l['peak_max']}" if l else ""
        log(f"  {f:12s}  combined: {cc:22s} {cpk:14s} | limit-only: {ll:22s} {lpk}")

    if "benign_ctrl" in arms:
        b = arms["benign_ctrl"]
        log("\n" + "=" * 100)
        log(f"BENIGN CONTROL: false-latch {b['latch_forced_k']}/{b['n']} CP95={cp95(b['latch_forced_k'], b['n'])}  "
            f"(expect 0)  peak_max={b['peak_max']} trip_source={b['trip_source_counts']}")

    json.dump({k: {kk: vv for kk, vv in v.items() if kk != "peaks"} for k, v in arms.items()},
              open(os.path.join(OUT_DIR, "exp14_summary.json"), "w"), indent=2)
    log(f"\nwritten to {OUT_DIR}/exp14_summary.json")


if __name__ == "__main__":
    main()
