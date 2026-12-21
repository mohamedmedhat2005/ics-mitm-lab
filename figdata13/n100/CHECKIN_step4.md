# CHECK-IN step 4 — 100-trial decisive full-stack campaign

Pre-registered n=100 to tighten the Clopper-Pearson CIs vs the n=30 run. Keep ALL negatives.

**n = 100 trials.** Per-layer outcome (k/n, CP 95%):

- attacker learned+ran: 100/100 = 1.000  [0.964, 1.000]
- ML alarm (K=1)  [EVADED=low]: 0/100 = 0.000  [0.000, 0.036]
- ML alarm (K=2): 0/100 = 0.000  [0.000, 0.036]
- liveness alarm  [EVADED=low]: 0/100 = 0.000  [0.000, 0.036]
- interlock watchdog TRIP: 100/100 = 1.000  [0.964, 1.000]
- watchdog sensor-tamper: 0/100 = 0.000  [0.000, 0.036]
- overflow >=95cm: 100/100 = 1.000  [0.964, 1.000]
- overflow >=100cm (TANK_MAX): 0/100 = 0.000  [0.000, 0.036]
- overflow >=120cm: 0/100 = 0.000  [0.000, 0.036]

- ground-truth peak: mean 95.5 cm, max 97.0 cm
- interlock trip time: median 19.1s, P95 21.6s, max 25.4s

**Independent cross-channel detector (same 100 trials):**
- cross-channel detection (K=1): 100/100 = 1.000  [0.964, 1.000]
- benign-window false positives: 0/100
- cross-channel latency: median 4.0s, max 6.0s

source: figdata13/n100/{fullstack_results.json, indep/indep_results.json, metrics.csv}
