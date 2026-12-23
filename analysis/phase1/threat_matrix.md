# Phase 1.4 - Threat coverage matrix

Defenses evaluated IN ISOLATION. The only integrated campaign was NOT under netem.

| Attack \ Defense | Liveness | Interlock | DPI-firewall | mTLS | Anti-ARP | ML-L8 |
|---|---|---|---|---|---|---|
| static replay (frozen level+hb) | detects | mitigates | not-in-path | design-level | detects | detects |
| looped replay (cycled window) | not-tested | not-tested | not-in-path | not-tested | design-level | design-level |
| adaptive replay (forged incrementing hb) | evaded | mitigates | not-in-path | design-level | detects | detects |
| direct PLC write (unauth., to 502) | not-in-path | mitigates | bypassed | bypassed | not-in-path | design-level |
| spoofed-HMI write (source-IP forged) | not-in-path | mitigates | bypassed | design-level | not-in-path | not-in-path |
| ARP spoof (L2 poisoning) | not-in-path | not-in-path | not-in-path | design-level | detects | not-in-path |
| sensor bias (REG_SENSOR_BIAS) | not-in-path | design-level | design-level | not-tested | not-in-path | design-level |

## Evidence per cell

### static replay (frozen level+hb)
- **Liveness** - detects: liv_attack_naive*.log; figdata11/liveness_latency (30/30, 4.03s); figdata3/b8_flatline.txt
- **Interlock** - mitigates: watchdog trips when true level>=95 cm; figdata11/interlock_v2 (29/29 delivered)
- **DPI-firewall** - not-in-path: replay is a read-channel MITM, not an unauthorized write through the proxy
- **mTLS** - design-level: mTLS would protect channel integrity, but plaintext 502 stays open (figdata3b/b6_mtls.txt); replay not run over mTLS
- **Anti-ARP** - detects: replay needs ARP poisoning to intercept; anti-ARP flags it: figdata11/antiarp (30/30)
- **ML-L8** - detects: LORO naive recall 0.964: analysis/phase1/ml_loro_pooled.csv

### looped replay (cycled window)
- **Liveness** - not-tested: no dedicated looped-replay log; only frozen(naive)/forged(adaptive) run
- **Interlock** - not-tested: same: not exercised as a distinct variant
- **DPI-firewall** - not-in-path: read-channel attack
- **mTLS** - not-tested: not run
- **Anti-ARP** - design-level: would still require ARP poisoning -> anti-ARP would flag, but not run
- **ML-L8** - design-level: roll_std/roll_range would see periodicity, but not run on looped data

### adaptive replay (forged incrementing hb)
- **Liveness** - evaded: NEGATIVE, kept: 0/15 isolated, 0/30 integrated; liv_attack_adaptive*.log; fail-open confirmed figdata11/failopen_v3
- **Interlock** - mitigates: trips 29/30 (1 inconclusive=attack not delivered): figdata11/interlock_v2/latency_v2.csv
- **DPI-firewall** - not-in-path: read-channel attack
- **mTLS** - design-level: plaintext 502 open; adaptive replay not run over mTLS
- **Anti-ARP** - detects: underlying ARP poisoning flagged: figdata11/antiarp (30/30)
- **ML-L8** - detects: LORO adaptive recall 0.997: analysis/phase1/ml_loro_pooled.csv

### direct PLC write (unauth., to 502)
- **Liveness** - not-in-path: liveness watches operator-channel freshness, not actuator writes
- **Interlock** - mitigates: if the write drives true level>=95 the watchdog latches safety (design+interlock logs)
- **DPI-firewall** - bypassed: blocked WHEN proxied (12/12, figdata9/firewall_samples.txt) but direct to PLC:502 SUCCEEDS: figdata3b/b1_bypass.txt (direct_pump_on isError=False); port-lock attempt failed (b2_closed.txt, iptables missing) -> Phase 2.1 run_portlock.sh still not tested
- **mTLS** - bypassed: plaintext 502 remains reachable under mTLS: figdata3b/b6_mtls.txt (direct_plaintext_under_mtls isError=False)
- **Anti-ARP** - not-in-path: no ARP step needed for a direct write
- **ML-L8** - design-level: ML observes the liveness channel, not raw actuator writes

### spoofed-HMI write (source-IP forged)
- **Liveness** - not-in-path: control-plane write, not a freshness event
- **Interlock** - mitigates: if write pushes level>=95 the watchdog latches (design-level)
- **DPI-firewall** - bypassed: source-IP auth defeated by using HMI IP: figdata3b/b3_spoofed_hmi.txt
- **mTLS** - design-level: mTLS cert would stop a spoofed HMI, but plaintext path open and not run
- **Anti-ARP** - not-in-path: IP spoof, not necessarily ARP
- **ML-L8** - not-in-path: write-path attack

### ARP spoof (L2 poisoning)
- **Liveness** - not-in-path: L2 delivery mechanism, not a freshness event itself
- **Interlock** - not-in-path: L2 mechanism
- **DPI-firewall** - not-in-path: L2, below the proxy
- **mTLS** - design-level: mTLS would make a successful MITM useless, not run against ARP
- **Anti-ARP** - detects: 30/30, 1.78s, 0/40 benign: figdata11/antiarp/
- **ML-L8** - not-in-path: L2 mechanism

### sensor bias (REG_SENSOR_BIAS)
- **Liveness** - not-in-path: bias changes value, not freshness
- **Interlock** - design-level: redundant-sensor cross-check (reg0 vs reg6) should catch primary-vs-redundant divergence; mechanism present (plc_server.py) but not run as an isolated bias attack
- **DPI-firewall** - design-level: reg7 write would be blocked if proxied; not run
- **mTLS** - not-tested: not run
- **Anti-ARP** - not-in-path: no ARP step
- **ML-L8** - design-level: frozen/biased level affects level features; not run as bias attack

