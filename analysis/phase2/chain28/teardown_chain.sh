#!/usr/bin/env bash
# Phase 2.8 - tear down the chained stack and restore the baseline lab.
set -u
cd ~/ics-mitm-lab || exit 1
MAIN="docker compose -f docker-compose.yml -f docker-compose.override.yml -f analysis/phase2/chain28/dc.chain28.yml"
PLCC=ics-mitm-lab-plc-1
MFW=modbusfw-modbusfw-1

# remove PLC port-lock
NS="docker run --rm --network container:$PLCC --cap-add NET_ADMIN ics-mitm-lab-attacker"
$NS iptables -D INPUT -p tcp --dport 502 -j PLC502 2>/dev/null
$NS iptables -F PLC502 2>/dev/null; $NS iptables -X PLC502 2>/dev/null
# remove DPI listen-only lock
NSF="docker run --rm --network container:$MFW --cap-add NET_ADMIN ics-mitm-lab-attacker"
$NSF iptables -D INPUT -p tcp --dport 502 -j FW502 2>/dev/null
$NSF iptables -F FW502 2>/dev/null; $NSF iptables -X FW502 2>/dev/null
# stop chain containers
$MAIN stop chain-stunnel-client chain-stunnel-server >/dev/null 2>&1
$MAIN rm -f chain-stunnel-client chain-stunnel-server >/dev/null 2>&1
# restore DPI firewall to default authorized writer (HMI IP)
( cd modbusfw && docker compose -f docker-compose.fw.yml up -d --force-recreate >/dev/null 2>&1 )
# restore HMI to baked (direct to PLC)
docker compose up -d --force-recreate hmi >/dev/null 2>&1
echo "[teardown] chained stack removed, lab restored"
