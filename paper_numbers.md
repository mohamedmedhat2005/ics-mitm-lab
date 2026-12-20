# paper_numbers.md — every final number for the paper, with its source log

Project: ics-mitm-lab (IEEE IPCS-2027 + CCY4301). Compiled 2026-12-20.
RULE: every number below traces to a raw log in this repo. CIs are Clopper-Pearson 95% (proportions)
or Student-t 95% (means). "n" is trials unless noted. Do NOT hand-edit numbers in the paper away
from these. Negative results are marked (NEG).

================================================================================
## 1. DATASET (Phase 2.7 ML corpus)
SOURCE: figdata12/dataset_stats.txt
- train: 109 recordings, 12,617 rows — attack 36.1% / benign 63.9% (l1=4558, l0=8059)
- held-out (new, sealed recordings): 44 recordings, 5,314 rows — attack 35.3% / benign 64.7%
  (l1=1875, l0=3439)
- 5 attack types x 10 train / 4 held-out: hb_perfect, low_slow, multi_reg, noise_match, poll_sync
- 6 benign conditions x 10 train / 4 held-out: baseline, setpoint, operator, restart, netem, drain
- (NEG) benign_netem train = 9 recordings not 10: first netem recording (09:36) produced no CSV
  (collector exited during first tc/netem perturbation). SOURCE: figdata12/collection.out lines 11-12
- sampling 1 Hz; ARP-MITM live on HMI<->PLC path during collection

================================================================================
## 2. TANK PROCESS MODEL (Phase 1.1 / recompute)
SOURCE: analysis/phase1/tank_model.tex (model), figdata11/tank_recompute/tank_metrics.txt (timings)
- discrete-time, dt = 1 s: L(k+1) = clamp(L(k) + 2*pump - 1*valve, 0, 120) cm
- pump inflow 2 cm/tick; valve outflow 1 cm/tick; initial 50 cm; hard clamp at TANK_MAX+20 = 120 cm
- safety override (evaluated first): if safety=1 -> (pump,valve)=(0,1) until L<=70 cm
- SAFETY_LIMIT = TANK_MAX-5 = 95 cm; SENSOR_MARGIN = 5 cm; redundant sensor noise {-1,0,0,1};
  primary (operator-visible) = L - bias
- overflow timing from forced pump-on: rise start 8.5 s | cross 100 cm 22.1 s | clamp 120 cm 32.2 s
- spill severity integral 95.48 cm.s

================================================================================
## 3. LIVENESS MONITOR (heartbeat stall detector)
SOURCE: figdata11/liveness_latency/latency_precise.csv ; figdata11/failopen_v3/ ;
        figdata11/failopen_n30/ ; threat matrix (analysis/phase1)
- static-replay detection: 30/30 = 1.000  CI[0.884, 1.000]
- alarm latency (static): 4.029 s  CI[4.025, 4.033]  (n=30)
- (NEG) adaptive-replay: liveness EVADED 0/30 = 0.000  CI[0.000, 0.116]  (the motivating gap)
- fail-open weakness vs fix (drop-all outage):
  - ORIGINAL fail-open: 0/30 alarms during outage  CI[0.000, 0.116]   (SOURCE: figdata11/failopen_n30/)
  - FIX fail-closed (LIVENESS_FIX=1): 30/30 = 1.000  CI[0.884, 1.000], mean first alarm 4.32 s [4.26, 4.37]
  - earlier n=5 confirmation: fail-open 0/5, fail-closed 5/5 mean 4.37 s  (SOURCE: figdata11/failopen_v3/summary.*)

================================================================================
## 4. ANTI-ARP DETECTION
SOURCE: figdata11/antiarp/attack_latency.csv , figdata11/antiarp/benign.csv
- detection rate: 30/30 = 1.000  CI[0.884, 1.000]
- detection latency: 1.779 s  CI[1.774, 1.784]  (n=30)
- benign false alarms: 0/40 = 0.000  CI[0.000, 0.088]

================================================================================
## 5. INTERLOCK (safety watchdog) — failure modes, fix, benign soak
SOURCE: figdata11/p24_interlock/ ; figdata11/p24b_failsafe/ ; figdata11/interlock/soak_watchdog.log
- benign false trips: 0/340 polls = 0.000  CI[0.000, 0.011]
- failure-mode scan (n=10/mode), trip / mean peak / overflow(>=120):
  - baseline     10/10 [0.69,1.0] / 95.3 / 0/10
  - sensorbias   10/10 [0.69,1.0] / 95.8 / 0/10
  - delay5s      10/10 [0.69,1.0] / 98.4 / 0/10
  - (NEG) linkloss  0/10 [0,0.31] / 120.9 / 10/10   (fail-dangerous before fix)
  - (NEG) kill      0/10 [0,0.31] / 121.0 / 10/10   (fail-dangerous before fix)
- loss-of-signal FIX (interlock-heartbeat reg9, INTERLOCK_FAILSAFE=1), n=10:
  - after/baseline  10/10 trip, 0/10 overflow, 0 false trips, peak 95.8
  - after/linkloss  10/10 trip, 0/10 overflow, mean post_release_peak 26.6 [14.1, 39.1]
  - after/kill      10/10 trip, 0/10 overflow, mean post_release_peak 20.1 [19.9, 20.3]

================================================================================
## 6. DPI FIREWALL (deep packet inspection, value-level checks)
SOURCE: figdata11/p22_dpi/ ; figdata11/dpi_soak/dpi_soak.csv ; figdata11/p21_ext/
- (NEG before fix) FC16/FC23 setpoint 9999 out-of-range: 30/30 ACCEPTED (bypass via HMI-IP spoof)
- after fix (modbusfw vals_written): out-of-range 0/30 blocked; in-range writes 30/30 still pass
- benign soak (authorized writes): 60/60 REACHED = 1.000 CI[0.940,1.000], 0 false blocks
- port-lock + HMI-via-DPI, adaptive FDI campaign (n=30):
  - overflow (>=100cm): 0/30 = 0.000  CI[0.000, 0.116]
  - attacker blocked (direct write): 30/30 = 1.000  CI[0.884, 1.000]
  - mean peak: 76.9 cm  CI[74.6, 79.1]
- (NEG limitation) authorization still source-IP based -> HMI-IP spoof passes auth (closed in Phase 2.8)

================================================================================
## 7. mTLS IDENTITY (stunnel)
SOURCE: figdata11/p23_mtls/ ; figdata11/p28_chain{,_fixed}/identity.{csv,txt}
- negative tests (n=10 each): no_cert 0/10, rogue-CA 0/10, expired 0/10, plaintext 0/10
- (NEG finding) verify=2 alone authenticates CA signature, NOT identity: wrong-CN cert signed by real
  CA reached 10/10
- FIX (checkHost=hmi-client + SAN re-issue): wrong_cn 0/10; valid_san positive control 10/10
- Phase 2.8 identity (both designs): nocert / rogue-cert / wrong-CN all 0/10 CI[0,0.308];
  HMI positive-control 10/10

================================================================================
## 8. IP-TAKEOVER BYPASS (Phase 2.8) + fix + campaign + latency
SOURCE: figdata11/p28_chain/bypass/bypass.csv (before) ; figdata11/p28_chain_fixed/bypass/bypass.csv (after)
        figdata11/p28_chain{,_fixed}/campaign/campaign.csv ; figdata11/p28_chain/latency/latency.csv
- (NEG before fix) internal plaintext legs reachable by IP takeover:
  - takeover stunnel-server(172.20.0.5) -> DPI:502 : 6/10 reached  CI[0.262, 0.878]
  - takeover DPI(172.20.0.2) -> PLC:502 : 10/10 reached  CI[0.692, 1.000]
- after fix (loopback-collapsed: stunnel+DPI inside PLC netns, PLC:502 loopback-locked, only TLS 5443 exposed):
  - takeover -> internal DPI:1502 : 0/10  CI[0.000, 0.308]
  - takeover -> PLC:502 : 0/10  CI[0.000, 0.308]
  - attacker -> internal 1502 directly : ConnectionRefused (not network-exposed)
- adaptive campaign n=30 (both designs): attacker_blocked 30/30 CI[0.884,1.0], overflow(>=120) 0/30, mean peak 78.3 cm
- latency (throughput req/s, p50 ms, handshake ms):
  - direct         2087 +/- 318 | p50 0.438 | p95 0.681 | p99 0.874 | hs 0.138
  - passthrough(m13 ref) 3221 +/- 215 | 0.278 | 0.373 | 0.852 | 0.076
  - firewall(DPI)  1255 +/- 125 | 0.660 | 1.200 | 1.427 | 0.151
  - mtls            949 +/-  75 | 1.001 | 3.446 | 6.768 | 0.213
  - chained_fixed   718 +/-  44 | 1.580 | 3.908 | 5.617 | hs 0.774

================================================================================
## 9. ML EVALUATION (Phase 2.7, honest no-leakage) — deployed detector = XGBoost full
SOURCE: figdata12/models2/eval_light2.log (+ results2.json). seed 42.
Protocol: tune hyperparams on train (GroupKFold AUC); LORO n=50; isotonic calibration;
threshold on validation benign at 1% & 5% FP; final numbers ONCE on held-out. No leakage.

9a. Generalization LORO AUC (full 13 feats) vs OLD inflated 0.74 +/- 0.20:
  - LogisticRegression  0.483 +/- 0.364  (held-out AUC 0.898)
  - RandomForest        0.792 +/- 0.199  (held-out AUC 0.950)
  - XGBoost             0.852 +/- 0.179  (held-out AUC 0.942)  <- best generalization, deployed
  - GroupKFold cv AUC: XGB 0.930+/-0.031, RF 0.932+/-0.037, LR 0.878+/-0.018

9b. Held-out per-class @ 5% FP, K=1. EXACT confusion counts (held-out scored rows = 5313 of 5314;
    engineer drops 1 row; attack support 1875, benign support 3438).
    SOURCE: figdata13/integrity/integrity_checks.log [1a] (counts) + figdata12/models2/results2.json
  - XGBoost:      TP=1017 FP=152 FN=858 TN=3286 | recall 0.542 [0.520,0.565], precision 0.870, F1 0.668; benign recall 0.956 (FP-rate 0.044)
  - RandomForest: TP=1213 FP=180 FN=662 TN=3258 | recall 0.647 [0.625,0.669], precision 0.871, F1 0.742; benign recall 0.948 (FP-rate 0.052)
  - LogisticReg:  recall 0.552 [0.529,0.575], precision 0.749, F1 0.636; benign recall 0.899 (FP-rate 0.101)
  - (NEG) true calibrated recall is ~0.55-0.65, NOT 1.000; the old "all 1.000" was an F1-max-threshold artifact

9c. Per-attack-type recall, held-out @ 5% FP, K=1 (CP CIs):
  type          RandomForest            XGBoost
  low_slow      0.752 [0.704,0.796]     0.873 [0.834,0.906]
  noise_match   0.766 [0.720,0.809]     0.766 [0.720,0.809]
  poll_sync     0.558 [0.507,0.607]     0.389 [0.340,0.439]
  multi_reg     0.828 [0.786,0.865]     0.566 [0.514,0.617]
  hb_perfect    0.357 [0.310,0.407]     0.166 [0.130,0.206]   <- (NEG) stealthy types hardest

9d. Temporal debounce K-sweep (XGBoost @5% FP): recall / held-out FP / max det-latency
  - K=1: 0.542 / 0.044 / 20 s
  - K=2: 0.497 / 0.036 / 21 s
  - K=3: 0.471 / 0.032 / 22 s
  (overflow safety margins: rise 8.5 s / cross-100cm 22 s / clamp-120cm 32 s)

9e. Heartbeat ablation (NEG, central): dropping heartbeat features breaks the calibrated operating point
  - no-hb LogisticReg "1% FP" -> 36.2% held-out FP (vs 0.021 with full features)
  - no-hb XGBoost @5% FP -> FP 0.158 (vs 0.044 full)

9f. Cost: XGBoost p50 0.345 ms/row (1.35M rows/s); LR 0.285 ms; RF 74 ms (~200x slower).
    peak eval RSS 227 MB (eval_light2.log last line).

(Older held-out cross-check, Phase 2.6, figdata11/p26_newrec/: RF recall 464/464=1.000, FP 0/380;
 LR recall 456/464=0.983, FP 12/380 — kept as a prior, superseded by the honest 2.7 operating points.)

================================================================================
## 10. ADVERSARIAL A — white-box constrained evasion (deployed XGBoost @5% FP, K=1)
SOURCE: figdata12/adv/adv_evasion.log , figdata12/adv/adv_results.json
- clean recall 1017/1875 = 0.542 (FP 0.044) -> under evasion 0/1875 = 0.000  CI[0.000, 0.002]
- per-type under evasion: low_slow, noise_match, poll_sync, multi_reg, hb_perfect ALL -> 0.000
- median knobs to evade = 2  => (NEG) HMI-channel ML fully evadable by a coherent MITM

## 11. ADVERSARIAL B — adversarial training (before -> after)
SOURCE: same adv_evasion.log
- clean recall 0.542 -> 0.485 ; clean FP 0.044 -> 0.043
- evasion recall 0.000 -> 0.334  CI[0.313, 0.356]   (higher = more robust)
- per-type evasion after: low_slow 0.710, noise_match 0.225, multi_reg 0.426, poll_sync 0.284, hb_perfect 0.056
- (NEG) partial robustness only: ~2/3 of evasions still succeed

## 12. ADVERSARIAL C — decisive full-stack adaptive adversary (n=30, live)
SOURCE: figdata12/fullstack/fullstack_results.{log,json} , figdata12/fullstack/metrics.csv
Per-layer outcome (k/n, CP 95%):
  - attacker learned+ran           30/30 = 1.000  [0.884, 1.000]
  - ML alarm (K=1)                  7/30  = 0.233  [0.099, 0.423]   (NEG: EVADED 23/30)
  - ML alarm (K=2)                  7/30  = 0.233  [0.099, 0.423]
  - liveness alarm                  0/30  = 0.000  [0.000, 0.116]   (NEG: evaded)
  - interlock watchdog TRIP         30/30 = 1.000  [0.884, 1.000]
  - watchdog sensor-tamper          0/30  = 0.000  [0.000, 0.116]   (NEG: containment not from tamper)
  - overflow >= 95 cm               30/30 = 1.000  [0.884, 1.000]
  - overflow >= 100 cm (TANK_MAX)   0/30  = 0.000  [0.000, 0.116]   <- HEADLINE containment
  - overflow >= 120 cm              0/30  = 0.000  [0.000, 0.116]
- ground-truth peak: mean 95.5 cm, max 97.0 cm
- interlock trip time: median 18.3 s, max 22.0 s
- ML detection latency when it did alarm: median 10.0 s (n=7)
- HEADLINE: independent physics interlock contains attacks that evade the ML; the 95 cm interlock
  (<=22 s) is the hard real-time layer, NOT the ML.

================================================================================
## 13. INDEPENDENT-CHANNEL DETECTION — Part D (the real fix for ML evasion)
SOURCE: figdata12/indep/indep_results.{log,json} (indep_channel_detect.py). Same n=30 live campaign as C.
Detector = cross-channel residual (independent off-path level minus operator-view level),
threshold TAU = SENSOR_MARGIN = 5 cm (not fit to attack data).
- cross-channel detection (K=1): 30/30 = 1.000  CI[0.884, 1.000]   (vs HMI-channel ML 7/30=0.233)
- cross-channel detection (K=2): 30/30 = 1.000  CI[0.884, 1.000]
- false positives (benign pre-attack window): 0/30 = 0.000  CI[0.000, 0.116]
  (benign residual pooled n=240: mean 0.35 cm, max 2 cm << TAU 5)
- detection latency: median 4.0 s, max 5.0 s after onset; fired BEFORE interlock trip on 30/30
- Part-A-style evasion of this detector: evade-and-stealthy 0/30 = 0.000  CI[0.000, 0.116]
  (to evade, attacker must show operator overshoot median 18 cm, max 30 cm -> lie exposed)
- BEFORE vs AFTER (same 30 trials): ML 7/30 -> cross-channel 30/30 ; under evasion ML 0/30 -> cross-channel 30/30
- (NEG/secondary) single-channel overfill invariant only 13/30 = 0.433 [0.255,0.626]
  (confounded by initial-condition drain; benign g_level-setpoint reaches +23) -> cross-channel is
  the principled detector, not single-channel physics
- LIMITATION (unchanged): assumes the ids-node direct PLC read is trustworthy; bar rises from
  "any on-path MITM" to "full host / sensor-path compromise" (forge reg6 at source)

================================================================================
## 14. STATISTICAL EXTRAS (step 2)   SOURCE: figdata13/extras/ml_extras.log (+ hyperparams.md)
14a Held-out PR-AUC (average precision) | Brier (prevalence 0.353):
  - RandomForest  PR-AUC 0.886 | Brier 0.083
  - XGBoost       PR-AUC 0.870 | Brier 0.090   (deployed)
  - LogisticReg   PR-AUC 0.777 | Brier 0.126
14b Deployed XGBoost calibration (held-out): Brier 0.0895 (val isotonic 0.0956) -> calibration holds out-of-sample
    (one sparse bin 0.145->1.000 low-count; curve otherwise ~diagonal)
14c McNemar exact (cross-channel vs learned ML, same 30 trials): contingency n11=7,n10=0,n01=23,n00=0
    -> b=0 / c=23 discordant ; exact 2-sided p = 2.38e-7 ; cont-corrected chi2 = 21.04 (df=1)
    => cross-channel detects strictly more (23 ML-missed caught, 0 reverse); significant
14d Trial-level bootstrap 95% CI (n=30, B=10000) agrees with Clopper-Pearson:
    ML 7/30 boot[0.100,0.400] (CP[0.099,0.423]) ; cross & interlock 30/30 boot[1,1]
14e Recording-level bootstrap 95% CI, held-out recall @5% FP (B=5000; wider than row-level, correct):
    RF 0.645 [0.522,0.770] ; XGB 0.542 [0.398,0.685] ; LR 0.552 [0.360,0.742]
14f Detection latency median / P95 / P99 (s):
    learned ML (when alarmed, n=7)  10.0 / 28.6 / 32.9   <- P99 exceeds 22s overflow => NOT time-critical
    cross-channel (n=30)            4.0 / 5.0 / 5.0
    interlock trip physical (n=30)  18.3 / 21.6 / 22.0    <- the hard real-time backstop

================================================================================
## NOTES FOR THE PAPER
- 30/30 proportions have CP lower bound ~0.884, not 1.0 (small n) — keep the CI in the paper.
- Keep every (NEG) line; they are load-bearing for the honesty of the layered-defense claim.
- Precision/F1 in 9b are DERIVED (recall/FP x class counts); if the paper needs exact TP/FP/TN/FN
  per model, recompute from figdata12/models2/results2.json rather than hand-typing.
