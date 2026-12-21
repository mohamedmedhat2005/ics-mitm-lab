# CHECK-IN step 3 — LIVE real-time cross-channel + ML evaluation

Real-time detector nodes (off-path PLC truth read + live HMI feed tail), not offline scoring. Keep ALL negatives.

**Attack trials: n=30**
- cross-channel detection: 30/30 = 1.000  [0.884, 1.000]
- live ML (XGBoost) detection: 0/30 = 0.000  [0.000, 0.116]
- interlock trip: 30/30 = 1.000  [0.884, 1.000]
- cross-channel latency: median 3.0s, P95 5.0s, max 30.0s

**Benign trials: n=10**
- cross-channel false alarms: 0/10 = 0.000  [0.000, 0.308]
- ML false alarms: 0/10 = 0.000  [0.000, 0.308]

**Impairment trials (netem 30ms/10ms/2% loss): n=5**
- cross-channel false alarms: 0/5 = 0.000  [0.000, 0.522]
- ML false alarms: 0/5 = 0.000  [0.000, 0.522]

**Read-timing skew:** mean 0.322s, max 0.563s (negligible vs TAU=5cm residual threshold)

**Outlier (not discarded):** trial `atk_30` took 30.0s to cross-channel-detect vs the 3.0s median -- that trial's randomly-drawn attack froze the operator-visible level and let the gap build slowly, so the residual only crossed TAU after ~30s (see ticks_atk_30.csv). Still caught before overflow (30/30).

source: figdata13/live/live_metrics.csv, figdata13/live/summary_*.json
