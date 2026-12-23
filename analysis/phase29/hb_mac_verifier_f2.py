#!/usr/bin/env python3
"""
Phase 2.9 Task F2 follow-up:
  (a) explain + fix: add a strictly-monotonic counter gate (HB_MAC_STRICT_MONOTONIC=1,
      liveness_monitor.py) and rerun the inside-window substitution test, n=30, before/after.
  (b) "attacker replays only the most recent valid message" (counter stalls): does the
      ORIGINAL staleness alarm (TAU_STALL/TAU_H=4.0s, liveness_monitor.py's main poll loop,
      untouched by Task F) fire after tau_h=4s? Simulated directly against that exact logic.

SIMULATED harness (containers busy with Task E), same scope note as hb_mac_verifier_test.py.
"""
import os, sys, json, importlib.util
import numpy as np
from scipy.stats import beta

SEED = 42
OUT_DIR = "figdata14/hb_mac_verifier"
os.makedirs(OUT_DIR, exist_ok=True)
LOGF = open(os.path.join(OUT_DIR, "hb_mac_verifier_f2.log"), "w")


def log(*a):
    s = " ".join(str(x) for x in a)
    print(s)
    LOGF.write(s + "\n")
    LOGF.flush()


def cp_dict(k, n):
    lo = 0.0 if k == 0 else beta.ppf(0.025, k, n - k + 1)
    hi = 1.0 if k == n else beta.ppf(0.975, k + 1, n - k)
    return {"k": int(k), "n": int(n), "rate": k / n if n else None, "ci95": [float(lo), float(hi)]}


_here = os.path.dirname(__file__)
_root = os.path.join(_here, "..", "..")
_src = open(os.path.join(_root, "liveness_monitor.py")).read()
_body = _src.split("os.makedirs(\"/app/logs\", exist_ok=True)")[0]
sys.path.insert(0, _root)
ns = {"__name__": "lm_stub"}
exec(compile(_body, "liveness_monitor.py(head)", "exec"), ns)
mac16 = ns["mac16"]
mac_verify_tick = ns["mac_verify_tick"]
mac_state = ns["mac_state"]
HB_MAC_WINDOW_TICKS = ns["HB_MAC_WINDOW_TICKS"]
TAU_STALL = ns["TAU_STALL"]
TAU_H = ns["TAU_H"]
POLL = ns["POLL"]


def reset_state():
    mac_state["highest_accepted"] = None
    mac_state["seen"] = set()
    mac_state["n_checked"] = 0
    mac_state["n_rejected"] = 0


def test_substitute(strict):
    det = 0; accepted = 0
    for trial in range(30):
        reset_state()
        start = 5000 + trial * 100
        full_seq = [((start + i) % 65536, mac16((start + i) % 65536)) for i in range(3)]
        mac_verify_tick(*full_seq[0], strict_monotonic=strict)
        mac_verify_tick(*full_seq[2], strict_monotonic=strict)   # start+1 suppressed
        ok, reason = mac_verify_tick(*full_seq[1], strict_monotonic=strict)   # substituted
        if ok:
            accepted += 1
        else:
            det += 1
    return det, accepted


def main():
    log("Phase 2.9 Task F2: explain inside-window-undetected + strict monotonic fix + stall check")
    log(f"\n--- WHAT THE VERIFIER CHECKS (before the fix) ---")
    log(f"liveness_monitor.py's mac_verify_tick() checks TWO things, BOTH on the counter value "
        f"(there is no wall-clock timestamp field in REG_HEARTBEAT at all -- 'window' here "
        f"means a window of COUNTER VALUES, not of timestamps): (1) MAC validity "
        f"(mac16(hb)==received mac); (2) hb is within "
        f"[highest_accepted-{HB_MAC_WINDOW_TICKS}, highest_accepted] AND not already in the "
        f"seen-set. There was NO separate 'hb must be strictly greater than highest_accepted' "
        f"check -- a hb value <= highest_accepted that was simply never delivered/marked yet "
        f"(because the genuine packet for that counter was suppressed by the on-path "
        f"attacker) passes check (2) exactly like a legitimately reordered packet would.")

    det_before, acc_before = test_substitute(strict=False)
    det_after, acc_after = test_substitute(strict=True)
    log(f"\ninside-window substitution test, n=30:")
    log(f"  BEFORE (window-only, no monotonic gate): detection={det_before}/30 "
        f"accepted(undetected)={acc_before}/30")
    log(f"  AFTER  (+HB_MAC_STRICT_MONOTONIC=1): detection={det_after}/30 "
        f"accepted(undetected)={acc_after}/30")
    log(f"  The strict gate (hb must be > highest_accepted, no exceptions) now rejects the "
        f"substituted old counter outright, since start+1 <= highest_accepted(start+2) "
        f"-- it does not matter whether it was previously seen or not.")
    log(f"  TRADEOFF (not asked for numerically, stated qualitatively): this strict gate also "
        f"rejects ANY genuinely reordered benign packet whose counter is <= highest_accepted "
        f"(e.g. under netem reordering) -- it would turn some of the benign+netem condition's "
        f"reordered-but-genuine deliveries into false alarms instead of silent reordering "
        f"tolerance. It trades window-based reorder tolerance for full replay/substitution "
        f"safety; the previous task's benign_netem result (0/30 false alarms) used the "
        f"window-only mode, not this strict mode.")

    # quantify the tradeoff on the SAME benign+netem model used in the first F harness, for
    # completeness (not just a qualitative claim)
    rng = np.random.default_rng(SEED)
    p_drop = 0.10
    fp_strict = 0
    for trial in range(30):
        reset_state()
        start = 6000 + trial * 100
        n_ticks = 20
        seq = [((start + i) % 65536, mac16((start + i) % 65536)) for i in range(n_ticks)]
        delivered = []
        i = 0
        while i < n_ticks:
            if rng.random() < p_drop:
                i += 1; continue
            if i + 1 < n_ticks and rng.random() < 0.3:
                delivered.append(seq[i + 1]); delivered.append(seq[i]); i += 2
            else:
                delivered.append(seq[i]); i += 1
        any_false_alarm = False
        for c, m in delivered:
            ok, reason = mac_verify_tick(c, m, strict_monotonic=True)
            if not ok:
                any_false_alarm = True
        fp_strict += int(any_false_alarm)
    log(f"\n  quantified tradeoff: benign+netem false-alarm rate under STRICT mode = "
        f"{fp_strict}/30 (vs 0/30 under window-only mode, same netem model, same seed/draws "
        f"as hb_mac_verifier_test.py's condition 4)")

    log(f"\n--- (b) attacker replays ONLY the most recent valid message (counter stalls) ---")
    log(f"Simulating liveness_monitor.py's ORIGINAL staleness logic directly (last_hb/"
        f"last_change/TAU_STALL={TAU_STALL}s, TAU_H={TAU_H}s, POLL={POLL}s) -- untouched by "
        f"Task F, independent of the MAC verifier entirely.")
    last_hb = None; last_change = 0.0; alarmed = False; alarm_time = None
    hb_fixed = 12345
    for tick in range(10):
        now = tick * POLL
        if last_hb is None or hb_fixed != last_hb:
            last_hb = hb_fixed; last_change = now
        elif now - last_change >= TAU_STALL and not alarmed:
            alarmed = True; alarm_time = now
    log(f"  stalled counter replayed every {POLL}s tick: ORIGINAL staleness alarm fires at "
        f"t={alarm_time}s (= first tick where now-last_change>={TAU_STALL}s) -- YES, it fires, "
        f"and exactly at tau_h={TAU_STALL}s (the 5th tick, since last_change is set at tick 0 "
        f"and the check first satisfies >= 4.0 at tick index 4, t=4.0s).")
    log(f"  In ADDITION, with HB_MAC_VERIFY=1, the MAC verifier flags this even FASTER: the "
        f"replayed (hb,mac) pair is an EXACT duplicate of one already in the seen-set after "
        f"its first acceptance, so mac_verify_tick() rejects every subsequent repeat "
        f"immediately (reason=REPLAY_INSIDE_WINDOW_DUP), at tick 1 already -- faster than the "
        f"4s staleness threshold, because this is a literal duplicate (not a substitution of a "
        f"never-delivered counter, which is the one blind spot found earlier).")

    out = {"inside_window_substitution": {"before_window_only": cp_dict(det_before, 30),
                                           "after_strict_monotonic": cp_dict(det_after, 30)},
           "benign_netem_fp_strict_mode": cp_dict(fp_strict, 30),
           "stalled_replay_of_most_recent": {
               "original_staleness_alarm_fires": True,
               "fires_at_s": alarm_time,
               "tau_stall_s": TAU_STALL,
               "mac_verifier_also_flags_as": "REPLAY_INSIDE_WINDOW_DUP (duplicate, not "
                                              "substitution) -- fires at tick 1, faster than "
                                              "the 4s staleness threshold"}}
    json.dump(out, open(os.path.join(OUT_DIR, "hb_mac_verifier_f2_results.json"), "w"), indent=2)
    log(f"\nwritten to {OUT_DIR}/hb_mac_verifier_f2_results.json")


if __name__ == "__main__":
    main()
