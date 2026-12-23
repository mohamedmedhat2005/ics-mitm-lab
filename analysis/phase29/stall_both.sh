#!/usr/bin/env bash
set -u
cd ~/ics-mitm-lab
echo "[runner] ARM A (FAILSAFE=0) ..."
bash analysis/phase29/stall_arm.sh 0 A 30 45 88 18
echo "[runner] ARM B (FAILSAFE=1) ..."
bash analysis/phase29/stall_arm.sh 1 B 30 45 88 18
echo "[runner] restoring defaults (plain compose, stale image, no mount/env) ..."
docker compose up -d --force-recreate plc >/dev/null 2>&1; sleep 4
docker compose up -d --force-recreate ids >/dev/null 2>&1; sleep 3
echo "STALL_ARMS_COMPLETE"
