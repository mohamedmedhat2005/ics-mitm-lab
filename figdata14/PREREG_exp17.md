# PREREG -- Experiment 17: two-sided cross-channel test (|rho| > tau)
Pre-registration (Phase 2.9, reviewer item 17). OFFLINE re-analysis of existing recordings; NO
new live Docker campaign. Written BEFORE the run. No commit, no push. Does not touch the deployed
detector, figdata12 results, plc_server.py, docker-compose, certs/, or any tag.

## Motivation
The deployed cross-channel test is ONE-SIDED: rho = x_r - x_o > tau (tau=5 cm, K=1), which catches
a hidden-HIGH level (operator shown LOW while the true off-path level x_r is HIGH -- the overflow
FDI). Reviewer item 17 asks for the TWO-SIDED test |rho| > tau, which also catches a hidden-LOW
level (operator shown HIGH while true is LOW), and asks what that costs in benign false alarms.

## Definitions (fixed before the run)
  x_o = operator-channel level (hmiview "level"); x_r = off-path loopback level (ground truth,
  max(reg0,reg6), ARP-immune). rho = x_r - x_o, aligned by merge_asof(direction="backward",
  tolerance=1.0s) so no row uses a future x_r (no look-ahead). onset = 8.0s.
  one-sided alarm (deployed): rho > tau            two-sided alarm (item 17): |rho| > tau
  tau = 5 cm, K = 1 (single-sample), identical to the deployed detector; nothing is retuned.
  Per-trial detection = any alarm at t_rel >= onset (timely). Benign FP measured BOTH trial-level
  (any alarming row in the trial) and row-level (fraction of benign rows alarming).

## Data (all existing on disk; read-only)
Attack (recall):
  - PRIMARY: 300 adaptive trials -- figdata13/n100 (multi_reg) + figdata14/n100_hb_perfect
    + figdata14/n100_poll_sync (100 each).
  - SECONDARY: Exp14 attack arms (10 fault x mode arms x 30 = 300 trials; multi_reg attack),
    rho = ground truth x_r vs hmiview x_o (the attack spoofs x_o low; the monitor-side fault in
    Exp14 does not alter ground or hmiview). Robustness confirmation only.
Benign (false alarms) -- ALL available benign data:
  - figdata13/soak (30 episodes)
  - pre-attack windows (t_rel < onset) of the 300 adaptive trials
  - Exp14 benign_ctrl (30 trials, no attack, no fault)
  - figdata13/live benign + impersonation (10 ben + 5 imp)

## Outcomes
  - Attack recall: one-sided vs two-sided, k/n with Clopper-Pearson 95% CI (expect identical --
    adaptive attacks are hidden-HIGH, rho > 0, so |rho| = rho on the detected rows).
  - Benign FP: one-sided vs two-sided, per source and pooled, trial-level AND row-level, each with
    a Clopper-Pearson 95% CI. The two-sided test can only ADD false alarms (the negative tail of
    benign rho); report the delta as-is.
  - Benign |rho| distribution (pooled and per source): max, 95th, 99th percentile, and the most
    negative signed rho, to show the margin to tau = 5 cm.

## Output / honesty
Writes only figdata14/exp17/{exp17_results.json, exp17.log}. Every number from this script on the
raw per-trial files; negatives kept as-is (if the two-sided test raises benign FP, it is reported
plainly). Report a small table: one-sided vs two-sided (recall and benign FP).

## Correction (2026-12-28) -- off-path sampling cadence
The first run merged operator-left (ground backward-filled), which downsampled rho to the ~1 Hz
operator cadence and under-reported the benign |rho| max as 2 cm. The off-path truth (ground) is
sampled at ~10 Hz. Independent raw verification (176k+ benign rows) found the true benign |rho|
max = 3 cm, consistent with the paper's existing |rho| <= 3 cm text. Fixed: rho is now evaluated
at the native off-path cadence -- each ground sample takes the most recent operator level via
merge_asof(backward, tol=1.0s). Still backward / no look-ahead (no future x_o). Effect: benign
|rho| max 2 -> 3 cm (margin to tau 3 -> 2 cm); recall UNCHANGED (adaptive one 297 / two 298,
exp14 arms one 299 / two 300); benign FP UNCHANGED at 0 (no benign row exceeds tau=5 at either
resolution).
