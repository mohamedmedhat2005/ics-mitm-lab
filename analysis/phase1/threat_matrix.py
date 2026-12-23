#!/usr/bin/env python3
"""
Phase 1.4 - Threat-coverage matrix (attack x defense), every cell backed by a
log file or explicitly marked "design-level" / "not tested".

Outcome vocabulary:
  detects      - defense raises an alarm / flags the attack (measured)
  mitigates    - defense drives the process to a safe state (measured)
  evaded       - attack defeats the defense (measured NEGATIVE result, kept)
  bypassed     - attack reaches the target around the defense (measured)
  not-in-path  - this defense does not sit on this attack's path (design)
  design-level - plausible from the design, NOT measured here
  not-tested   - not exercised; reason given

IMPORTANT: every defense was evaluated IN ISOLATION unless a cell says otherwise.
The only multi-defense ("integrated") campaign in the repo was NOT run under
netem (see REPORT_AR.md / CLAUDE_HANDOFF.md correction).

Outputs: analysis/phase1/threat_matrix.csv , threat_matrix.md
"""
import csv, os

HERE = os.path.dirname(os.path.abspath(__file__))

DEFENSES = ["Liveness", "Interlock", "DPI-firewall", "mTLS", "Anti-ARP", "ML-L8"]

# (attack): { defense: (outcome, evidence) }
M = {
    "static replay (frozen level+hb)": {
        "Liveness":     ("detects",   "liv_attack_naive*.log; figdata11/liveness_latency (30/30, 4.03s); figdata3/b8_flatline.txt"),
        "Interlock":    ("mitigates", "watchdog trips when true level>=95 cm; figdata11/interlock_v2 (29/29 delivered)"),
        "DPI-firewall": ("not-in-path", "replay is a read-channel MITM, not an unauthorized write through the proxy"),
        "mTLS":         ("design-level", "mTLS would protect channel integrity, but plaintext 502 stays open (figdata3b/b6_mtls.txt); replay not run over mTLS"),
        "Anti-ARP":     ("detects",   "replay needs ARP poisoning to intercept; anti-ARP flags it: figdata11/antiarp (30/30)"),
        "ML-L8":        ("detects",   "LORO naive recall 0.964: analysis/phase1/ml_loro_pooled.csv"),
    },
    "looped replay (cycled window)": {
        "Liveness":     ("not-tested", "no dedicated looped-replay log; only frozen(naive)/forged(adaptive) run"),
        "Interlock":    ("not-tested", "same: not exercised as a distinct variant"),
        "DPI-firewall": ("not-in-path", "read-channel attack"),
        "mTLS":         ("not-tested", "not run"),
        "Anti-ARP":     ("design-level", "would still require ARP poisoning -> anti-ARP would flag, but not run"),
        "ML-L8":        ("design-level", "roll_std/roll_range would see periodicity, but not run on looped data"),
    },
    "adaptive replay (forged incrementing hb)": {
        "Liveness":     ("evaded",    "NEGATIVE, kept: 0/15 isolated, 0/30 integrated; liv_attack_adaptive*.log; fail-open confirmed figdata11/failopen_v3"),
        "Interlock":    ("mitigates", "trips 29/30 (1 inconclusive=attack not delivered): figdata11/interlock_v2/latency_v2.csv"),
        "DPI-firewall": ("not-in-path", "read-channel attack"),
        "mTLS":         ("design-level", "plaintext 502 open; adaptive replay not run over mTLS"),
        "Anti-ARP":     ("detects",   "underlying ARP poisoning flagged: figdata11/antiarp (30/30)"),
        "ML-L8":        ("detects",   "LORO adaptive recall 0.997: analysis/phase1/ml_loro_pooled.csv"),
    },
    "direct PLC write (unauth., to 502)": {
        "Liveness":     ("not-in-path", "liveness watches operator-channel freshness, not actuator writes"),
        "Interlock":    ("mitigates", "if the write drives true level>=95 the watchdog latches safety (design+interlock logs)"),
        "DPI-firewall": ("bypassed",  "blocked WHEN proxied (12/12, figdata9/firewall_samples.txt) but direct to PLC:502 SUCCEEDS: figdata3b/b1_bypass.txt (direct_pump_on isError=False); port-lock attempt failed (b2_closed.txt, iptables missing) -> Phase 2.1 run_portlock.sh still not tested"),
        "mTLS":         ("bypassed",  "plaintext 502 remains reachable under mTLS: figdata3b/b6_mtls.txt (direct_plaintext_under_mtls isError=False)"),
        "Anti-ARP":     ("not-in-path", "no ARP step needed for a direct write"),
        "ML-L8":        ("design-level", "ML observes the liveness channel, not raw actuator writes"),
    },
    "spoofed-HMI write (source-IP forged)": {
        "Liveness":     ("not-in-path", "control-plane write, not a freshness event"),
        "Interlock":    ("mitigates", "if write pushes level>=95 the watchdog latches (design-level)"),
        "DPI-firewall": ("bypassed",  "source-IP auth defeated by using HMI IP: figdata3b/b3_spoofed_hmi.txt"),
        "mTLS":         ("design-level", "mTLS cert would stop a spoofed HMI, but plaintext path open and not run"),
        "Anti-ARP":     ("not-in-path", "IP spoof, not necessarily ARP"),
        "ML-L8":        ("not-in-path", "write-path attack"),
    },
    "ARP spoof (L2 poisoning)": {
        "Liveness":     ("not-in-path", "L2 delivery mechanism, not a freshness event itself"),
        "Interlock":    ("not-in-path", "L2 mechanism"),
        "DPI-firewall": ("not-in-path", "L2, below the proxy"),
        "mTLS":         ("design-level", "mTLS would make a successful MITM useless, not run against ARP"),
        "Anti-ARP":     ("detects",   "30/30, 1.78s, 0/40 benign: figdata11/antiarp/"),
        "ML-L8":        ("not-in-path", "L2 mechanism"),
    },
    "sensor bias (REG_SENSOR_BIAS)": {
        "Liveness":     ("not-in-path", "bias changes value, not freshness"),
        "Interlock":    ("design-level", "redundant-sensor cross-check (reg0 vs reg6) should catch primary-vs-redundant divergence; mechanism present (plc_server.py) but not run as an isolated bias attack"),
        "DPI-firewall": ("design-level", "reg7 write would be blocked if proxied; not run"),
        "mTLS":         ("not-tested", "not run"),
        "Anti-ARP":     ("not-in-path", "no ARP step"),
        "ML-L8":        ("design-level", "frozen/biased level affects level features; not run as bias attack"),
    },
}


def main():
    attacks = list(M.keys())
    # CSV (long form: one row per cell)
    with open(os.path.join(HERE, "threat_matrix.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["attack", "defense", "outcome", "evidence"])
        for a in attacks:
            for d in DEFENSES:
                o, ev = M[a][d]
                w.writerow([a, d, o, ev])

    # Markdown grid + evidence list
    with open(os.path.join(HERE, "threat_matrix.md"), "w") as f:
        f.write("# Phase 1.4 - Threat coverage matrix\n\n")
        f.write("Defenses evaluated IN ISOLATION. The only integrated campaign was NOT under netem.\n\n")
        f.write("| Attack \\ Defense | " + " | ".join(DEFENSES) + " |\n")
        f.write("|" + "---|" * (len(DEFENSES) + 1) + "\n")
        for a in attacks:
            f.write(f"| {a} | " + " | ".join(M[a][d][0] for d in DEFENSES) + " |\n")
        f.write("\n## Evidence per cell\n\n")
        for a in attacks:
            f.write(f"### {a}\n")
            for d in DEFENSES:
                o, ev = M[a][d]
                f.write(f"- **{d}** - {o}: {ev}\n")
            f.write("\n")
    print("wrote: threat_matrix.csv, threat_matrix.md")
    # quick console grid
    cols = ["attack"] + DEFENSES
    print("\t".join(cols))
    for a in attacks:
        print(a[:34].ljust(34) + "\t" + "\t".join(M[a][d][0] for d in DEFENSES))


if __name__ == "__main__":
    main()
