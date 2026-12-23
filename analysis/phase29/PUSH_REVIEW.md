# PUSH_REVIEW — pre-push integrity, disk, and provenance audit (2026-12-23)

Generated this session while the user was away. Constraints honored: no campaigns, no commit,
no push, no sudo. Nothing deleted except Docker **build cache** (the one allowed cleanup) and
one flawed intermediate backup this session had just created. No results/logs/figdata/images/
volumes removed. `docker system prune` / `docker image prune` NOT run.

--------------------------------------------------------------------------------
## 1. DISK

Filesystem `/dev/sda1`: 99G total.
- BEFORE: 81G used / 14G free / **86%**.
- Action taken: `docker builder prune -f` → reclaimed **3.586 GB** of build cache (build cache
  only; no image/volume/container/result touched).
- AFTER: 76G used / **19G free / 81%**.

(User reported 97% at crash time; measured 86% at session start — some space had already been
reclaimed before this session, or the crash-time figure predates it.)

### What uses the space
Docker (`docker system df`) is the dominant consumer:
| type | size | reclaimable |
|---|---|---|
| Images | 11.09 GB | 10.73 GB (96%) |
| Build Cache | 3.586 GB → **0** (pruned) | — |
| Local Volumes | 70.53 MB | 70.53 MB (artex_pgdata, 0 links) |
| Containers | 3.3 MB | 3.0 MB |

Repo `/home/test/ics-mitm-lab` = **42 MB** total (figdata14 13M, figdata13 8.3M, figdata11 7.2M,
figdata12 2.6M). The repo is NOT the problem.

`/home/test` = 17 GB.

### Cleanup candidates — LISTED ONLY, NOT DELETED (need user approval)
Large Docker images unrelated to this project (do NOT `prune` — user rule):
- `artex:local` 5.96 GB (unique 5.886 GB) — biggest single reclaimable item
- `vulnerables/web-dvwa` 712 MB (8 years old) · `w3af_local` 775 MB · `docker-attacker` 675 MB
- `zeek/zeek` 501 MB · `jasonish/suricata` 426 MB · `docker-webapp`/`docker-victim`/`docker-server`
- ~25 `<none>` dangling images (≈1–2 GB), e.g. `f65c6a2…` 368 MB, `a3c40a6…` 286 MB
- `artex_pgdata` volume 70.53 MB (0 links)

Large non-project files in `/home/test` (forensics / pentest artifacts from other work):
- `SCHARDT.img` 4.6 GB + `SCHARDT.00{2..8}` ≈ 636 MB each (~4.4 GB) — forensic image split (~9 GB)
- `unallocated.dd` 2.9 GB · `.sliver` 1.4 GB · `.BurpSuite` 1.3 GB · `.local` 1.0 GB · `.cache` 662 MB

None of the above was deleted. Reclaiming the `<none>` dangling images and the `artex` image
would free the most, but both are outside the allowed-cleanup scope and need the user's call.

--------------------------------------------------------------------------------
## 2. INTEGRITY — ALL CHECKS PASS

- `git fsck --full`: clean. Only 3 dangling objects (1 tree, 2 commits) — normal history
  residue (amend/rebase/lost-found), NOT corruption. No missing/broken objects.
- `.git/index.lock`: absent. No other `*.lock` in `.git`. (No stale lock to clear.)
- figdata14 parse: **80/80 JSON parse OK, 727/727 CSV parse OK**, zero empty/zero malformed.
- Stall arms: `arm_A/metrics.csv` = **30** data rows (trials 1..30 distinct); `arm_B/metrics.csv`
  = **30** data rows (trials 1..30 distinct). ✓
- n=100 campaigns: `n100_hb_perfect` = **100**, `n100_poll_sync` = **100**,
  `n100_hb_perfect_failsafe` = **100** data rows, each trials 1..100 distinct. ✓

--------------------------------------------------------------------------------
## 3. BACKUP — DONE (≥5 GB free: 19 GB available)

- File: `/home/test/ics_backup_20261223.tar.gz`
- Excludes: `.git`, venvs, `__pycache__`, `*.pyc`.
- Integrity: `gzip -t` OK. 3372 entries. Verified `.git`=0, `__pycache__`=0, `*.pyc`=0 inside.
  Key results confirmed present (stall_summary.json, FINAL_REPORT_phase29.md, paper_numbers.md).
- **Size: 5.8 MB.**
- Note: the first attempt accidentally included `.git` (a `./`-prefix mismatch defeated the
  exclude); detected via a post-build audit and rebuilt correctly. The flawed intermediate
  (same filename) was overwritten — it was a this-session artifact, not a result.

--------------------------------------------------------------------------------
## 4. PUSH LIST (do NOT push — prepared only)

Spec resolved to **2225 files**, total **15.2 MiB**, **no file over 50 MB** (largest = 207 KiB,
`figdata14/stall_inject/arm_B/hmiview_30.csv`).

Included (per spec): `analysis/phase1`, `analysis/phase2`, `analysis/phase29`,
`analysis/p20_*.sh`, `analysis/tank_metrics.py`, `analysis/phase27/sensitivity.py`,
`figdata10`, `figdata11`, `figdata13/sensitivity`,
`figdata13/deep/review/run2_prefix_fix_only`, `figdata14`, `modbusfw/dc.chain.yml`,
`run_portlock.sh`, and the modified source: `.gitignore`, `defense/watchdog.py`,
`docker-compose.yml`, `hmi/hmi_client.py`, `liveness_monitor.py`, `modbusfw/modbus_fw.py`,
`mtls/certs/ca.srl`, `plc/plc_server.py`, `shared/config.py`, `train_liveness.py`.
Full enumerated list: `/tmp/.../scratchpad/pushlist.txt` (regenerate from the spec; it is in
the scratchpad, not the repo).

Excluded by the filter (28 files dropped), as required:
- **14 cert/key files** under `analysis/phase2/chain28/certs/` — incl. **private keys**
  `hmi-key.pem`, `rogue-ca-key.pem`, `rogue-key.pem`, `wrongcn-key.pem` (and the public certs +
  CSRs, excluded too for safety). **None of these are in the push list.**
- 1 `__pycache__` `.pyc`; 13 `*_scratch` nested log copies (from the importlib-exec pattern).
- (`CLAUDE.md`, `DOCTOR_PLAN.md`, `CLAUDE_HANDOFF.md`, `AGENTS.md`, `*.phase2bak` — none were in
  the candidate set to begin with; filter confirmed.)

### Secret scan of all 2225 files
- PRIVATE KEY blocks: **none**.
- password / passphrase / api_key / secret_key / auth_token / bearer assignments: **none**.
- AWS `AKIA…` / GitHub `ghp_…` / Slack `xox…` tokens: **none**.
- User email (PII): **none** in any listed file.
- **ONE FLAG (needs your decision, not removed):** `shared/config.py:19`
  `HB_KEY = b"ics-lab-hb-key"` — a hardcoded demo HMAC key. It is **already committed in HEAD**
  (commit `ed37c88`) and, per the handoff, already on `origin/main` — so pushing the modified
  `config.py` does **not newly expose** it. It is a lab/demo secret, not a credential to a real
  system. Decision for you: rotate it / move to an env var before the paper release, or accept
  it as a published demo key. Left in place (no edit without your approval).

`mtls/certs/ca.srl` IS in the push list (it is "modified source") — this is an OpenSSL serial
number file, **public, not a key**; safe.

--------------------------------------------------------------------------------
## 5. hb_mac_live_test.log EMPTY — results ARE supported (NOT unsupported)

`figdata14/hb_mac_verifier/hb_mac_live_test.log` is 0 bytes — but that is only the **captured
stdout log**. The raw results live in the sibling file
**`figdata14/hb_mac_verifier/hb_mac_live_test_results.json`** (604 bytes, valid JSON):
- `forged_no_key_live`: k=30, n=30, rate=1.000, CI95 [0.884, 1.0]  → the "forged 30/30"
- `benign_netem_live`:  k=1,  n=30, rate=0.033, CI95 [0.0008, 0.172] → the "benign impaired 1/30"

Producer: `analysis/phase29/hb_mac_live_test_container.py` — LIVE (real asyncio pymodbus 3.6.9
server + real `ModbusTcpClient` over a real loopback TCP socket inside the plc container;
time-compressed 0.1 s tick). The script writes `/tmp/hb_mac_live_results.json`, which was copied
to the figdata path; the `.log` capture of its stdout simply came out empty.

**Verdict: SUPPORTED** — the two live numbers trace to a real, non-empty raw JSON.
Caveat (honest): that JSON holds only the **aggregate** k/n. The **per-trial** detail (which of
the 30 trials was the single false alarm, and its counter) is NOT recorded — consistent with the
handoff's H2 note ("diagnosing that 1/30's exact trial = UNVERIFIED / not logged"). So: aggregate
supported, per-trial breakdown unsupported.

--------------------------------------------------------------------------------
## 6. NUMBER → SOURCE MAP (paper_numbers.md + FINAL_REPORT_phase29.md)

70 distinct source paths are cited across the two documents. **Every one resolves to an existing
file or directory — ZERO numbers cite a non-existent source.**

- **54 cited sources are inside THIS push batch** (figdata11/*, figdata14/*, analysis/phase1,2,27,29).
- **6 modified-source files** the docs cite (`defense/watchdog.py`, `plc/plc_server.py`,
  `shared/config.py`, `hmi/hmi_client.py`, `liveness_monitor.py`, `modbusfw/modbus_fw.py`) are
  also in the push batch.
- **10 cited sources are OUTSIDE this push batch** and rely on the PRIOR push (already on
  `origin/main` up to 71ad5c9, per handoff) — all confirmed present on disk:
  `figdata12/{dataset_stats.txt,collection.out,models2/,adv/,fullstack/,indep/}`,
  `figdata13/{extras/,integrity/}`, plus tracked `hmi/Dockerfile` and the `modbusfw/chain2-dpi`
  build context.

### Flag (expected, not an error)
`paper_numbers.md` sections 1, 9–14 (dataset, ML eval, adversarial A/B/C, independent-channel,
statistical extras) are sourced from `figdata12/` and `figdata13/{extras,integrity}`, which are
**NOT in this push batch**. Their numbers are fully sourced, but only if the earlier commits
remain on the remote. A fresh clone of *only* this batch would be missing those source files.
This is normal incremental-push behavior; stated so you can confirm the prior push is intact
before relying on the combined set.

**No number without a source was found in either document.**

--------------------------------------------------------------------------------
## SUMMARY
1. Disk: freed 3.586 GB build cache → 19 GB / 81% free. Big reclaimables (artex image 5.96 GB,
   dangling images, SCHARDT forensic files) listed, not touched.
2. Integrity: git clean, no lock, 80 JSON + 727 CSV parse OK, stall arms 30/30, n=100 all 100.
3. Backup: `/home/test/ics_backup_20261223.tar.gz`, 5.8 MB, tested, correct excludes.
4. Push list: 2225 files / 15.2 MiB / none >50 MB; 14 cert+key files excluded; secret scan clean
   except the pre-existing public demo `HB_KEY` in config.py (flagged for your decision).
5. hb_mac live results: SUPPORTED by `hb_mac_live_test_results.json` (the empty file is only the
   stdout log); per-trial detail not logged.
6. Number→source map: all 70 cited sources exist; none missing. Sections 1/9–14 depend on the
   already-pushed figdata12/13 (not in this batch).

NO commit, NO push, NO deletion of results performed. Awaiting user.
