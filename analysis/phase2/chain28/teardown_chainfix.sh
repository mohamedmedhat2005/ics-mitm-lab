#!/usr/bin/env bash
# Tear down the Phase 2.8 FIXED (loopback-collapsed) chained stack and restore baseline.
set -u
cd ~/ics-mitm-lab
COMPOSE="docker compose -f docker-compose.yml -f docker-compose.override.yml -f analysis/phase2/chain28/dc.chain28fix.yml"
PLCC=ics-mitm-lab-plc-1
NS="docker run --rm --network container:${PLCC} --cap-add NET_ADMIN ics-mitm-lab-attacker"

# remove the loopback-only lock
$NS iptables -D INPUT -p tcp --dport 502 -j PLC502 2>/dev/null || true
$NS iptables -F PLC502 2>/dev/null || true
$NS iptables -X PLC502 2>/dev/null || true

# stop/remove the fixed-design containers
$COMPOSE stop chain2-stunnel-client chain2-dpi chain2-stunnel-server >/dev/null 2>&1
$COMPOSE rm -f chain2-stunnel-client chain2-dpi chain2-stunnel-server >/dev/null 2>&1

# restore HMI to baked (direct PLC) by recreating from base compose
docker compose up -d --force-recreate hmi >/dev/null 2>&1
echo "[teardown] fixed chained stack removed, lab restored"
