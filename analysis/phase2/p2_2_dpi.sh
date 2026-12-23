#!/usr/bin/env bash
# Phase 2.2 - DPI completeness. Writes through the firewall for FC5/6/15/16/23,
# in-range + out-of-range, to pump/valve/setpoint/safety/protected regs. Two
# sources: (a) attacker real IP (expect all writes blocked - unauthorized),
# (b) HMI-IP spoof (same IP 172.20.0.20, attacker MAC) to exercise the value
# checks. isError=1 => firewall/PLC rejected; isError=0 => forwarded+accepted.
# Raw per-trial logs under figdata11/p22_dpi/.
set -u
cd ~/ics-mitm-lab || exit 1
OUT=figdata11/p22_dpi; mkdir -p "$OUT"
N=${N:-30}
ATKC=$(docker ps --format '{{.Names}}' | grep -m1 attacker)
FWC=$(docker ps --format '{{.Names}}' | grep -m1 modbusfw)
FWIP=172.20.0.2; HMIIP=172.20.0.20

docker cp analysis/phase2/dpi_probe.py "$ATKC:/tmp/dpi_probe.py"

restore_hmi_ip="no"
cleanup(){
  [ "$restore_hmi_ip" = yes ] && docker exec "$ATKC" ip addr del "$HMIIP/24" dev eth0 2>/dev/null
  docker exec "$FWC" sh -c 'rm -f /app/KEY' 2>/dev/null
  docker compose start hmi >/dev/null 2>&1
  echo "[cleanup] removed spoof IP + KEY, restarted hmi"
}
trap cleanup EXIT

run_battery(){ # src label  n  csv
  local SRC="$1" LABEL="$2" NN="$3" CSV="$4"
  echo "case,fc,trial,isError,detail" > "$CSV"
  for i in $(seq 1 "$NN"); do
    docker exec "$ATKC" python3 /tmp/dpi_probe.py "$SRC" "$FWIP" 2>/dev/null | \
      while IFS=, read -r case fc err det; do echo "$case,$fc,$i,$err,$det" >> "$CSV"; done
  done
  echo "  [$LABEL] n=$NN -> $CSV"
}

echo "[2.2] (a) baseline from attacker REAL IP (expect ALL writes blocked: unauthorized source)"
run_battery self "attacker-real-ip" 10 "$OUT/dpi_realip.csv"

echo "[2.2] (b) HMI-IP SPOOF (stop hmi, attacker claims 172.20.0.20, KEY=maintenance mode)"
docker compose stop hmi >/dev/null 2>&1; sleep 2
docker exec "$ATKC" ip addr add "$HMIIP/24" dev eth0 2>/dev/null && restore_hmi_ip=yes
docker exec "$FWC" sh -c 'echo maint > /app/KEY'       # unlock setpoint path to exercise bounds
FWLINES=$(docker logs "$FWC" 2>&1 | wc -l)
run_battery "$HMIIP" "hmi-ip-spoof" "$N" "$OUT/dpi_spoof.csv"
docker logs "$FWC" 2>&1 | tail -n +"$((FWLINES+1))" | grep -iE 'BLOCKED|TAMPER|LOCKED|OUT-OF|RATE|SEMANTIC|unauthorized|protected' | sort | uniq -c > "$OUT/fw_block_reasons.txt"

echo; echo "=== (a) attacker real IP: forwarded(isError=0) per case ==="
awk -F, 'NR>1{t[$1]++; if($4==0)a[$1]++} END{for(c in t) printf "  %-26s accepted %d/%d\n",c,a[c]+0,t[c]}' "$OUT/dpi_realip.csv" | sort
echo "=== (b) HMI-IP spoof: forwarded(isError=0) per case  [0=fully blocked, N=fully bypassed] ==="
awk -F, 'NR>1{t[$1]++; if($4==0)a[$1]++} END{for(c in t) printf "  %-26s accepted %d/%d\n",c,a[c]+0,t[c]}' "$OUT/dpi_spoof.csv" | sort
echo "=== firewall block reasons (spoof run) ==="; cat "$OUT/fw_block_reasons.txt"
