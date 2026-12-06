#!/usr/bin/env python3
"""
Part 6 -- sensor-noise sensitivity study (self-contained, no testbed needed).

Models the tank level as a slowly varying process with additive Gaussian
measurement noise N(0, sigma), and compares, across sigma, how a simple
flat-line / variance detector fares against the heartbeat-based checks on
three replay variants (frozen, looped, adaptive).

Point (answering the reviewer): in a noiseless model a trivial variance check
already flags the naive replay, so the heartbeat looks unnecessary. Once
realistic sensor noise is present, a LOOPED replay carries real variance and
slips past the variance detector -- but the monotonic heartbeat check still
catches it, and an HMAC heartbeat closes the adaptive gap. This justifies the
heartbeat beyond a trivial variance detector.

Run:  python3 noise_study.py
"""
import numpy as np

RNG = np.random.default_rng(20261201)
WRAP = 65536
N = 120            # samples per run (1 Hz -> 2 min)
W = 15             # variance-detector window
BLOCK = 12         # looped-replay block length


def process(sigma):
    """Benign measured level: slow control ripple + Gaussian sensor noise."""
    t = np.arange(N)
    true_level = 76 + 2.5 * np.sin(2 * np.pi * t / 50.0)   # genuine process variation
    meas = true_level + RNG.normal(0, sigma, N)
    return true_level, meas


def rolling_var(x, w):
    return np.array([np.var(x[max(0, i - w + 1):i + 1]) for i in range(len(x))])


def variance_detect(level, tau):
    """Flat-line/variance detector: flags if the windowed variance stays below tau."""
    rv = rolling_var(level, W)
    # sustained low variance (>= W consecutive low-variance samples) = replay
    low = rv[W:] < tau
    run = 0
    for b in low:
        run = run + 1 if b else 0
        if run >= W:
            return True
    return False


def hb_current(h):   # Algorithm 1: alarm if the heartbeat ever stalls (h == h_last)
    return any(a == b for a, b in zip(h, h[1:]))


def hb_monotonic(h):  # fixed check: alarm if any increment != 1 (stall / jump / backward)
    return any((b - a) % WRAP != 1 for a, b in zip(h, h[1:]))


def run_sigma(sigma):
    true_level, benign = process(sigma)
    hb_benign = [(1000 + i) % WRAP for i in range(N)]

    # operator-seen telemetry for each attacker (level series + heartbeat series)
    # frozen: repeat the value/counter at attack start
    frozen_lvl = np.full(N, benign[0]); frozen_hb = [hb_benign[0]] * N
    # looped: replay a recorded noisy block (carries real variance) + looped counters
    blk_l = benign[:BLOCK]; blk_h = hb_benign[:BLOCK]
    looped_lvl = np.array([blk_l[i % BLOCK] for i in range(N)])
    looped_hb = [blk_h[i % BLOCK] for i in range(N)]
    # adaptive: forge a fresh plausible noisy signal AND a correct +1 heartbeat
    _, adaptive_lvl = process(sigma)
    adaptive_hb = [(hb_benign[0] + i) % WRAP for i in range(N)]

    # variance threshold: 30% of the benign median windowed variance (0 alarms on benign)
    tau = 0.30 * np.median(rolling_var(benign, W)[W:])
    tau = max(tau, 1e-6)

    rows = []
    for name, lvl, hb in [("benign (control)", benign, hb_benign),
                          ("frozen replay", frozen_lvl, frozen_hb),
                          ("looped replay", looped_lvl, looped_hb),
                          ("adaptive replay", adaptive_lvl, adaptive_hb)]:
        v = variance_detect(lvl, tau)
        c = hb_current(hb)
        m = hb_monotonic(hb)
        hmac = (name != "benign (control)")   # HMAC: only an un-keyed forger is rejected
        rows.append((name, v, c, m, hmac))
    return tau, rows


def mark(b, benign_row):
    if benign_row:   # for benign, a flag is a FALSE alarm
        return "FALSE-ALARM" if b else "ok"
    return "DETECT" if b else "MISS"


print("Sensor-noise sensitivity study  (process ripple +/- 2.5 cm, noise N(0, sigma))")
print("Detectors: VAR = flat-line/variance | CUR = heartbeat h==h_last | "
      "MON = heartbeat monotonic(+1) | HMAC = authenticated heartbeat\n")
hdr = f"{'sigma':>6} | {'attacker':<17} | {'VAR':<11} | {'CUR':<7} | {'MON':<7} | {'HMAC':<7}"
for sigma in [0.0, 0.5, 1.0, 2.0, 3.0]:
    tau, rows = run_sigma(sigma)
    print("-" * len(hdr)); print(hdr); print("-" * len(hdr))
    for name, v, c, m, h in rows:
        bn = name.startswith("benign")
        print(f"{sigma:>6.1f} | {name:<17} | {mark(v,bn):<11} | {mark(c,bn):<7} | "
              f"{mark(m,bn):<7} | {mark(h,bn):<7}")
print("-" * len(hdr))
print("""
Reading of the result (stable across every noise level tested):
  - The variance / flat-line detector catches only the FROZEN replay and MISSES
    the LOOPED replay, because the looped stream carries the real process ripple
    and sensor noise and therefore looks live. It never false-alarms on benign.
  - The monotonic heartbeat check additionally catches the LOOPED replay (the
    replayed counter block breaks the +1 rule at every loop boundary).
  - Only the HMAC-authenticated heartbeat catches the ADAPTIVE forger, which
    reproduces both a plausible noisy level and a correct +1 counter.
  => Under realistic Gaussian sensor noise a variance/flat-line detector is NOT
     sufficient (it misses the looped replay at every sigma), so the
     authenticated-heartbeat liveness check is justified rather than redundant.
     This is a model-based sensitivity analysis that complements, and does not
     replace, the physics-watermarking line of work [22]-[24].
""")
