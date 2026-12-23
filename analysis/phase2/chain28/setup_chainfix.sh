#!/usr/bin/env bash
# Phase 2.8 FIXED (loopback-collapsed) design: bring up the chained stack with the
# stunnel-server + DPI INSIDE the PLC network namespace, then lock PLC:502 to
# loopback only. The only network-exposed port on the PLC becomes the TLS port 5443.
set -eu
cd ~/ics-mitm-lab
COMPOSE="docker compose -f docker-compose.yml -f docker-compose.override.yml -f analysis/phase2/chain28/dc.chain28fix.yml"
PLCC=ics-mitm-lab-plc-1
NS="docker run --rm --network container:${PLCC} --cap-add NET_ADMIN ics-mitm-lab-attacker"

echo "[1/4] PLC up (base) ..."
$COMPOSE up -d plc >/dev/null 2>&1

echo "[2/4] DPI + stunnel-server (in PLC netns), HMI + stunnel-client ..."
# --no-build: images are prebuilt (mtls image needs network for apk; this lab is
# isolated, so never rebuild it here). Build chain2-dpi separately beforehand.
$COMPOSE up -d --no-build --force-recreate hmi chain2-dpi chain2-stunnel-server chain2-stunnel-client >/dev/null 2>&1
sleep 4

DPIC=$(docker ps --format '{{.Names}}' | grep chain2-dpi | head -1)
echo "    DPI container: ${DPIC:-NONE}"
# KEY needed only to reach setpoint value-checks; pump/valve pass without it
printf 'maint' | docker exec -i "$DPIC" tee /app/KEY >/dev/null 2>&1 || true

echo "[3/4] lock PLC:502 to loopback only (DROP all network access to 502) ..."
$NS iptables -N PLC502 2>/dev/null || $NS iptables -F PLC502
$NS iptables -A PLC502 -i lo -j ACCEPT
$NS iptables -A PLC502 -j DROP
$NS iptables -C INPUT -p tcp --dport 502 -j PLC502 2>/dev/null || $NS iptables -I INPUT -p tcp --dport 502 -j PLC502
echo "    PLC502 chain:"; $NS iptables -S PLC502

echo "[4/4] ready. Exposed on PLC netns: only TCP 5443 (TLS). 502 is loopback-only."
echo "    container IPs:"; for c in $PLCC ics-mitm-lab-hmi-1; do echo "      $c = $(docker inspect -f '{{(index .NetworkSettings.Networks "ics-mitm-lab_ics_net").IPAddress}}' $c)"; done
