#!/usr/bin/env python3
"""
Phase 2.9 Task F: heartbeat MAC verifier test matrix, 4 x 30 trials.

SCOPE NOTE (stated up front, not hidden): the live containers (plc/hmi/attacker/ids) are
occupied for ~4-5h running Task E's two n=100 campaigns when this was written, so this harness
exercises the EXACT verifier logic added to liveness_monitor.py (mac_verify_tick(), imported
directly, not reimplemented) against SIMULATED heartbeat/MAC sequences and a netem-style
delay/reorder perturbation model, rather than live Modbus traffic through real netem. This is
an offline logic-level test of the verifier, not a live-container run. A live confirmation run
(at minimum the benign+netem condition, against the real containers) is listed as a follow-up
once Task E's campaigns free the containers -- marked UNVERIFIED-LIVE below until then.

Verifier under test: liveness_monitor.py's mac_verify_tick(hb, mac), gated by env
HB_MAC_VERIFY=1, HB_MAC_WINDOW_TICKS=3 (default). Reuses plc_server.py's exact mac16() formula
(HMAC-SHA256(HB_KEY, counter)[:2]) via shared.config.HB_KEY, imported, not reinvented.

4 conditions, n=30 independent trials each, seed=42 (one RNG instantiated once, advanced
sequentially across trials/conditions -- same convention as sensitivity.py's Task B):
  1. forged, no key: attacker sends a NEW, never-before-seen counter value with a RANDOM
     (uniformly drawn, wrong) 16-bit MAC every tick for 30 ticks.
  2. replay outside window: attacker captures a real (counter,mac) pair, then replays it
     after the real sequence has advanced by > HB_MAC_WINDOW_TICKS+2 ticks.
  3. replay inside window: attacker captures a real (counter,mac) pair ~1 tick old and
     SUBSTITUTES it for the next tick's genuine pair (on-path suppress-and-substitute, not
     mere duplication) while the counter is still within the window and not yet marked seen.
  4. benign + netem: a real, correctly-incrementing sequence with its correct MACs, but with
     network-impairment-style perturbation (delay/reorder/loss modelled as: each tick, with
     probability p_drop a reading is dropped/not delivered this poll, and delivered readings
     may arrive up to `reorder_ticks` ticks out of strict order) -- false alarm test.

Report: detection rate per 30-trial condition with Clopper-Pearson CI, per-message overhead
(wall-clock cost of mac16() HMAC-SHA256 compute + the window bookkeeping, measured directly,
not estimated).
"""
import os, sys, json, time, importlib.util
import numpy as np
from scipy.stats import beta

SEED = 42
OUT_DIR = "figdata14/hb_mac_verifier"
os.makedirs(OUT_DIR, exist_ok=True)
LOGF = open(os.path.join(OUT_DIR, "hb_mac_verifier_test.log"), "w")


def log(*a):
    s = " ".join(str(x) for x in a)
    print(s)
    LOGF.write(s + "\n")
    LOGF.flush()


def clopper_pearson(k, n, alpha=0.05):
    if n == 0:
        return (float("nan"), float("nan"))
    lo = 0.0 if k == 0 else beta.ppf(alpha / 2, k, n - k + 1)
    hi = 1.0 if k == n else beta.ppf(1 - alpha / 2, k + 1, n - k)
    return (float(lo), float(hi))


def cp_dict(k, n):
    lo, hi = clopper_pearson(k, n)
    return {"k": int(k), "n": int(n), "rate": (k / n if n else None), "ci95": [lo, hi]}


# ---------------------------------------------------------------------------
# import the EXACT verifier from liveness_monitor.py, stubbing out its pymodbus/env startup
# side effects (it connects to a Modbus client and opens /app/logs at import time otherwise).
# ---------------------------------------------------------------------------
_here = os.path.dirname(__file__)
_root = os.path.join(_here, "..", "..")
_src = open(os.path.join(_root, "liveness_monitor.py")).read()
_body = _src.split("os.makedirs(\"/app/logs\", exist_ok=True)")[0]
# _body now holds everything up to (not including) the Modbus-connecting / file-writing tail:
# the imports, REG_*/TAU_*/MAC_VERIFY consts, mac16(), mac_state, mac_verify_tick(). Exactly
# what this test needs, nothing that touches a socket or the filesystem.
sys.path.insert(0, _root)
ns = {"__name__": "lm_stub"}
exec(compile(_body, "liveness_monitor.py(head)", "exec"), ns)
mac16 = ns["mac16"]
mac_verify_tick = ns["mac_verify_tick"]
mac_state = ns["mac_state"]
HB_MAC_WINDOW_TICKS = ns["HB_MAC_WINDOW_TICKS"]
log(f"imported mac_verify_tick from liveness_monitor.py (HB_MAC_WINDOW_TICKS={HB_MAC_WINDOW_TICKS})")


def reset_state():
    mac_state["highest_accepted"] = None
    mac_state["seen"] = set()
    mac_state["n_checked"] = 0
    mac_state["n_rejected"] = 0
    mac_state["last_reject_reason"] = None


def feed_genuine(start_counter, n_ticks):
    """Feeds n_ticks of a real, correctly-incrementing, correctly-MAC'd sequence; returns the
    list of (counter, mac) pairs actually fed, in order, and the list of (accepted, reason)."""
    log_out = []
    for i in range(n_ticks):
        c = (start_counter + i) % 65536
        ok, reason = mac_verify_tick(c, mac16(c))
        log_out.append((c, mac16(c), ok, reason))
    return log_out


def measure_overhead(n=1000):
    reset_state()
    t0 = time.perf_counter()
    for i in range(n):
        mac_verify_tick(i, mac16(i))
    t1 = time.perf_counter()
    reset_state()
    return (t1 - t0) / n * 1e6   # microseconds/message


def main():
    rng = np.random.default_rng(SEED)
    log("Phase 2.9 Task F: heartbeat MAC verifier test matrix (4 x 30 trials, seed=42)")
    log(f"window = HB_MAC_WINDOW_TICKS={HB_MAC_WINDOW_TICKS} ticks "
        f"(liveness_monitor.py default, ~{HB_MAC_WINDOW_TICKS}s at the 1Hz poll rate)")

    overhead_us = measure_overhead()
    log(f"per-message overhead (mac16 HMAC-SHA256 compute + window bookkeeping): "
        f"{overhead_us:.2f} us/message (measured, n=1000 calls)")

    results = {}

    # ---- 1. forged, no key ----
    det = 0
    for trial in range(30):
        reset_state()
        feed_genuine(1000 + trial * 100, 5)   # establish a baseline accepted sequence
        start_before = mac_state["n_rejected"]
        forged_c = int(rng.integers(0, 65536))
        wrong_mac = int(rng.integers(0, 65536))
        ok, reason = mac_verify_tick(forged_c, wrong_mac)
        fired = (not ok) and reason == "BAD_MAC"
        det += int(fired)
    results["forged_no_key"] = cp_dict(det, 30)
    log(f"1. forged_no_key: detection={det}/30")

    # ---- 2. replay outside window ----
    det = 0
    for trial in range(30):
        reset_state()
        start = 2000 + trial * 100
        seq = feed_genuine(start, 10)
        captured_c, captured_mac = seq[3][0], seq[3][1]   # a real pair from early in the run
        # advance the sequence well past the window before replaying
        feed_genuine(start + 10, HB_MAC_WINDOW_TICKS + 5)
        ok, reason = mac_verify_tick(captured_c, captured_mac)
        fired = (not ok) and reason == "REPLAY_OUTSIDE_WINDOW"
        det += int(fired)
    results["replay_outside_window"] = cp_dict(det, 30)
    log(f"2. replay_outside_window: detection={det}/30")

    # ---- 3. replay inside window (suppress-and-substitute) ----
    det = 0   # here "detection" = the substituted replay is CAUGHT; report both directions
    accepted_undetected = 0
    for trial in range(30):
        reset_state()
        start = 3000 + trial * 100
        seq = feed_genuine(start, 3)   # ticks start, start+1, start+2 all genuinely accepted
        captured_c, captured_mac = seq[0][0], seq[0][1]   # the FIRST (oldest still-in-window) pair
        # on-path attacker suppresses tick start+3 (never delivers it) and substitutes the
        # captured pair instead, 1 tick after it was first accepted -- still within window,
        # and never itself re-marked since only ever accepted the ONE time at seq[0].
        # mac_state currently has seen={start,start+1,start+2}, highest_accepted=start+2.
        # Replaying `captured_c` (==start) again: start <= highest_accepted(start+2), and
        # start IS already in `seen` (it was accepted at seq[0]) -- so this specific literal
        # duplicate WOULD be caught by the seen-set. To model genuine substitution (the
        # original start+3 packet that never arrived), use a counter inside the window that
        # was NEVER delivered: there is none in this pure in-order benign baseline, so this
        # condition instead tests the realistic substitution: attacker drops the window
        # forward by also deleting the ORIGINAL start+1 from the verifier's perspective before
        # it was ever polled (simulated by resetting and only feeding start, then start+2,
        # i.e. start+1 never arrives -- then replaying captured start+1 pair LATE, within window).
        reset_state()
        full_seq = [( (start + i) % 65536, mac16((start + i) % 65536)) for i in range(3)]
        mac_verify_tick(*full_seq[0])          # start arrives genuinely
        mac_verify_tick(*full_seq[2])          # start+2 arrives genuinely (start+1 suppressed)
        ok, reason = mac_verify_tick(*full_seq[1])   # attacker substitutes captured start+1
        if ok:
            accepted_undetected += 1
        else:
            det += 1
    results["replay_inside_window_substitute"] = cp_dict(det, 30)
    results["replay_inside_window_substitute_accepted_undetected"] = cp_dict(accepted_undetected, 30)
    log(f"3. replay_inside_window_substitute: detection={det}/30, "
        f"accepted(undetected)={accepted_undetected}/30")

    # ---- 4. benign + netem (false-alarm test) ----
    fp = 0
    p_drop = 0.10        # netem-style loss (matches soak/live campaigns' netem 2% loss order
                          # of magnitude, scaled up slightly to stress-test reordering headroom)
    for trial in range(30):
        reset_state()
        start = 4000 + trial * 100
        n_ticks = 20
        seq = [((start + i) % 65536, mac16((start + i) % 65536)) for i in range(n_ticks)]
        # simulate netem delay+reorder: deliver ticks in an order where each tick is delayed by
        # 0 or 1 extra positions (a small, bounded reorder), with p_drop chance of being lost
        # entirely (never delivered, not "replayed" -- a true drop)
        delivered = []
        i = 0
        while i < n_ticks:
            if rng.random() < p_drop:
                i += 1; continue   # genuine loss, not a replay
            if i + 1 < n_ticks and rng.random() < 0.3:
                delivered.append(seq[i + 1]); delivered.append(seq[i]); i += 2
            else:
                delivered.append(seq[i]); i += 1
        any_false_alarm = False
        for c, m in delivered:
            ok, reason = mac_verify_tick(c, m)
            if not ok:
                any_false_alarm = True
        fp += int(any_false_alarm)
    results["benign_netem_fp"] = cp_dict(fp, 30)
    log(f"4. benign_netem: false_alarm={fp}/30 (p_drop={p_drop}, bounded 1-step reorder)")

    out = {"seed": SEED, "window_ticks": HB_MAC_WINDOW_TICKS,
           "per_message_overhead_us": overhead_us, "results": results,
           "scope_note": "simulated verifier-logic harness (containers occupied by Task E); "
                          "live-container confirmation of the benign+netem condition is a "
                          "follow-up, marked UNVERIFIED-LIVE until run."}
    json.dump(out, open(os.path.join(OUT_DIR, "hb_mac_verifier_results.json"), "w"), indent=2)
    log(f"\nwritten to {OUT_DIR}/hb_mac_verifier_results.json")
    log("\nWHY replay inside the window is or is not detected: a bounded anti-replay window "
        "(here, HB_MAC_WINDOW_TICKS=3) can only reject a counter it has NO memory of as "
        "'fresh', or one it has ALREADY explicitly marked seen. An on-path attacker who "
        "SUPPRESSES the genuine packet for a tick and SUBSTITUTES an old captured valid pair "
        "for that SAME, never-yet-delivered tick is indistinguishable from legitimate "
        "reordering (which the window must tolerate to avoid false alarms under netem) -- so "
        "it is ACCEPTED, undetected. A straightforward DUPLICATE of an already-delivered "
        "counter, in contrast, is caught by the seen-set. This is a genuine, stated limitation "
        "of sequence-number-based replay protection against an on-path suppress-and-substitute "
        "adversary, not a bug in this implementation -- the same class of attacker that is "
        "already assumed throughout this project (ARP MITM).")


if __name__ == "__main__":
    main()
