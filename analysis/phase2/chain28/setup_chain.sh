#!/usr/bin/env bash
# Phase 2.8 - bring up the chained cryptographic-identity deployment:
#   HMI app -(loopback)-> stunnel client (HMI netns, CN=hmi cert) ==TLS==>
#   stunnel server (verify=2, CA pinned, checkHost=hmi) -> DPI firewall
#   (AUTHORIZED_WRITERS = stunnel-server IP, listening only to it) ->
#   PLC (port-locked: accept only the DPI + loopback).
# Idempotent-ish: safe to re-run. Does NOT tear down on its own (tests call teardown).
set -u
cd ~/ics-mitm-lab || exit 1
MAIN="docker compose -f docker-compose.yml -f docker-compose.override.yml -f analysis/phase2/chain28/dc.chain28.yml"
SRV_IP=172.20.0.5
DPI_IP=172.20.0.2
PLCC=ics-mitm-lab-plc-1
MFW=modbusfw-modbusfw-1

echo "[1/5] DPI firewall with AUTHORIZED_WRITERS=$SRV_IP"
( cd modbusfw && AUTHORIZED_WRITERS=$SRV_IP docker compose -f docker-compose.fw.yml -f dc.chain.yml up -d --force-recreate >/dev/null 2>&1 )

echo "[2/5] HMI (PLC_TARGET=127.0.0.1) + chain stunnel server"
$MAIN up -d --force-recreate hmi chain-stunnel-server >/dev/null 2>&1
sleep 4
echo "[3/5] chain stunnel client sidecar (HMI netns)"
$MAIN up -d --force-recreate chain-stunnel-client >/dev/null 2>&1
sleep 4

echo "[4/5] PLC port-lock (accept only DPI $DPI_IP + loopback + mtls-server)"
MSC=$(docker ps --format '{{.Names}}' | grep -m1 mtls-server)
MSIP=$( [ -n "$MSC" ] && docker inspect -f '{{(index .NetworkSettings.Networks "ics-mitm-lab_ics_net").IPAddress}}' "$MSC" )
NS="docker run --rm --network container:$PLCC --cap-add NET_ADMIN ics-mitm-lab-attacker"
$NS iptables -N PLC502 2>/dev/null; $NS iptables -F PLC502
$NS iptables -A PLC502 -i lo -j ACCEPT
$NS iptables -A PLC502 -s "$DPI_IP" -j ACCEPT
[ -n "${MSIP:-}" ] && $NS iptables -A PLC502 -s "$MSIP" -j ACCEPT
$NS iptables -A PLC502 -j DROP
$NS iptables -C INPUT -p tcp --dport 502 -j PLC502 2>/dev/null || $NS iptables -I INPUT -p tcp --dport 502 -j PLC502
echo "   PLC502 chain:"; $NS iptables -S PLC502

echo "[5/5] DPI listen-only lock (accept :502 only from $SRV_IP)"
NSF="docker run --rm --network container:$MFW --cap-add NET_ADMIN ics-mitm-lab-attacker"
$NSF iptables -N FW502 2>/dev/null; $NSF iptables -F FW502
$NSF iptables -A FW502 -i lo -j ACCEPT
$NSF iptables -A FW502 -s "$SRV_IP" -j ACCEPT
$NSF iptables -A FW502 -j DROP
$NSF iptables -C INPUT -p tcp --dport 502 -j FW502 2>/dev/null || $NSF iptables -I INPUT -p tcp --dport 502 -j FW502
echo "   FW502 chain:"; $NSF iptables -S FW502

echo "[setup] chained stack up. server=$SRV_IP dpi=$DPI_IP mtls=${MSIP:-none}"
