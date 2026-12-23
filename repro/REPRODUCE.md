# Reproduction guide

This file tells you how to rebuild the environment and re-run every experiment behind the
numbers in `paper_numbers.md`. It does not re-state the numbers themselves (see that file
and `REPORT_AR.md`), only how to regenerate them.

## 1. Environment

- Host OS used for all reported runs: Linux (Kali amd64), 15 GiB RAM + 8 GiB swap
  (`/swapfile`, confirmed via `swapon --show`).
- Docker + docker-compose for the testbed (`docker-compose.yml`): plc, hmi, attacker, ids
  containers on a `172.20.0.0/24` network (PLC `.10`, HMI `.20`, attacker `.30`).
- Two Python runtimes were used:
  1. **Container Python** (pymodbus 3.6.9, pinned per-service in each `Dockerfile`) — runs
     `plc_server.py`, `hmi_client.py`, `collector.py`, `fdi27.py`, `watchdog.py`, etc. *inside*
     the containers. No ML libraries needed there.
  2. **Host analysis venv** (CPU-only, no GPU used anywhere in this project) — runs all
     `analysis/phase27/*.py` scripts (feature engineering, model training/calibration,
     adversarial example generation, live detector). Exact pinned versions:
     see `repro/requirements-analysis.txt` (captured via `pip freeze` from the venv actually
     used for every number in this round). Python 3.14.6 on both host and venv.
     ```
     python3.14 -m venv xgbvenv
     xgbvenv/bin/pip install -r repro/requirements-analysis.txt
     ```
     Note: the captured `scikit-learn==1.10.0` is a pre-release/dev build; it emits a
     `C` kwarg deprecation warning on `LogisticRegression` that does not change the fit
     (equivalent to `alpha=1/C`). Pin exactly this version to match reported numbers bit-for-bit;
     a different sklearn release may shift GroupKFold tie-breaking in edge cases.

## 2. Bring up the testbed

```
docker compose up -d --build
```
Wait for `docker ps` to show all 4 containers `Up`. The PLC listens on `172.20.0.10:502`
(Modbus/TCP); it is reachable directly from the host (off-path — the attacker's ARP poisoning
only targets the HMI<->PLC link, never the host), which is how the independent ids-node /
cross-channel detector observes ground truth.

## 3. mTLS certs (optional component, Phase 2.x)

Private keys are deliberately NOT committed (`.gitignore` covers `*.pem`/`*.key`/`*.csr`). The
demonstration keys in early public commits are REVOKED and must never be reused; generate your
own local chain before running any TLS component.

**3a. Base mTLS certs** (used by `mtls/server.conf` + `mtls/client.conf`, verify=2, no checkHost):
```
bash repro/gen_certs.sh mtls/certs
```
Reconstructs a CN=ICS-CA self-signed CA plus CN=mtls-server and CN=hmi-client leaf certs
(2048-bit RSA), matching the historical tracked public certs (`mtls/certs/ca.pem`,
`server-cert.pem`, `client-cert.pem`). Produces local-only `ca-key.pem`, `*-key.pem`, and the
combined `server.pem` / `client.pem`.

**3b. Hardened-chain certs** (Phase 2.8 chain, `analysis/phase2/chain28/dc.chain28*.yml`):
```
bash repro/gen_chain28_certs.sh mtls/certs analysis/phase2/chain28/certs
```
The hardened chain pins the stunnel server with `verify=2` + `checkHost=hmi`, so its stunnel
CLIENT must present identity **hmi**, not `hmi-client`. This script signs, from the SAME CA as
3a (`mtls/certs/ca.pem`):
- `analysis/phase2/chain28/certs/hmi.pem` — CN=hmi, SAN=DNS:hmi; this is the file the chain
  mounts as `/etc/stunnel/client.pem` (see `dc.chain28.yml` / `dc.chain28fix.yml`). The chain
  server keeps using `mtls/certs/server.pem` (CN=mtls-server) and `mtls/certs/ca.pem`.
- `wrongcn.pem` — CN=attacker, correctly CA-signed (negative test: `checkHost=hmi` must reject it).
- `rogue.pem` + `rogue-ca.pem` — CN=hmi signed by an untrusted ROGUE-CA (negative test: CA
  pinning must reject it).
Do NOT weaken or remove `checkHost`. All of these are local-only demonstration keys.

## 4. Dataset collection (figdata12/)

See `repro/DATASET.md`. To regenerate from scratch:
```
bash analysis/phase27/collect.sh      # base collection
bash analysis/phase27/run_expand.sh   # expansion reps (brings netem etc. to full counts)
```
Recording-level values will differ (live network timing); aggregate class balance and recording
counts should match `figdata12/dataset_stats.txt` modulo the documented `benign_netem` 9/10 gap.

## 5. Model selection + held-out evaluation (figdata12/models2/)

```
xgbvenv/bin/python analysis/phase27/eval_light.py    # GroupKFold(5) selection, LORO, held-out
xgbvenv/bin/python analysis/phase27/eval_light2.py   # calibration, operating points (fp1/fp5), latency
```
Seeds: `SEED = 42` fixed at the top of both files (and `adv_evasion.py`). Best hyperparameters
per model are in `repro/model_configs.json` (sourced verbatim from `figdata12/models2/results2.json`).

## 6. Adversarial evasion (Part A/B) + independent-channel defense (Part D)

```
xgbvenv/bin/python analysis/phase27/adv_evasion.py
xgbvenv/bin/python analysis/phase27/indep_channel_detect.py figdata12/fullstack figdata12/indep
```

## 7. Full-stack live campaigns (Part C style, n=30 and n=100)

```
bash analysis/phase27/fullstack_campaign.sh 30 45     # n=30, 45s/trial
bash analysis/phase27/fullstack_n100.sh 100 45        # n=100, 45s/trial, RAM-guarded
```
Each writes `metrics.csv` + `fullstack_results.json` under its `OUT` dir; score the independent
detector on the same trials with `indep_channel_detect.py <OUT> <OUT>/indep`.

## 8. Scaled soak (benign-only endurance)

```
bash analysis/phase27/soak.sh 18000 600 9000 1200 6000   # ~5h benign + impairment + restart
xgbvenv/bin/python analysis/phase27/analyze_soak.py
```

## 9. Live real-time cross-channel + ML evaluation (Phase 2.7 step 3)

Requires the `collector.py` fix shipped in this round (`f.flush()` after every row — without it,
`docker exec tail -n1 hmiview.csv` sees a stale/empty file for the first ~13+ s of every trial
because Python's default file buffering delays the on-disk write; this silently truncated the
observed window in the first smoke test and is not a result, it is an instrumentation bug that
was found and fixed before any reported live-eval numbers were collected).
```
bash analysis/phase27/live_campaign.sh <N_attack> <N_benign> <N_impair> <duration_s>
```
Runs `analysis/phase27/live_detectors.py` per trial as the real-time detector process (off-path
PLC read for truth + live HMI feed tail + online XGBoost + cross-channel residual + interlock
trip timing + CPU/RSS). Output under `figdata13/live/`.

## 10. Deep-learning comparison (Phase 2.7 step 7, lower priority)

Not yet implemented in this round. When it is, it must reuse the exact same LORO + held-out +
Clopper-Pearson protocol and the same Part-A white-box evasion attack against each model, with
per-epoch RAM monitoring and OOM/overfit recorded as a result (not glossed over) if it occurs.

## 11. Tagged release / Zenodo DOI

Suggested flow (not yet executed — ask before tagging/pushing, since this repo's commits have so
far stayed local-only):
```
git tag -a v2.7.0 -m "Phase 2.7: AI-strengthening round (ML eval, adversarial A/B/C,
independent-channel D, n=100 campaign, 5h soak, live eval)"
```
Then connect the GitHub repo to Zenodo (https://zenodo.org/account/settings/github/) before
pushing the tag, so the push triggers an automatic archive + DOI mint. No secrets are in the
tree (`repro/`, `.gitignore` reviewed this round — only public certs are tracked, no private
keys, no `.env`, no credentials).
