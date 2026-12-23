#!/usr/bin/env bash
# Phase 2.3 - mTLS negative tests (ground truth = reached the PLC through the
# tunnel or not). n=10 per case. Uses a python ssl probe inside the attacker.
set -u
cd ~/ics-mitm-lab || exit 1
OUT=figdata11/p23_mtls; mkdir -p "$OUT"; CSV="$OUT/mtls_neg.csv"
N=${N:-10}
ATKC=$(docker ps --format '{{.Names}}' | grep -m1 attacker)
SRC=/tmp/claude-1000/-home-test-ics-mitm-lab/61713b8d-f32f-4d57-90e7-f82fd0e63fc2/scratchpad/mtls_neg
echo "case,trial,reached_plc,detail" > "$CSV"

docker exec "$ATKC" sh -c 'mkdir -p /tmp/neg'
docker cp mtls/certs/client.pem "$ATKC:/tmp/neg/valid.pem"
docker cp mtls/certs/client-key.pem "$ATKC:/tmp/neg/valid-key.pem"
docker cp "$SRC/rogue.pem"      "$ATKC:/tmp/neg/rogue.pem"
docker cp "$SRC/rogue-key.pem"  "$ATKC:/tmp/neg/rogue-key.pem"
docker cp "$SRC/wrongcn.pem"    "$ATKC:/tmp/neg/wrongcn.pem"
docker cp "$SRC/wrongcn-key.pem" "$ATKC:/tmp/neg/wrongcn-key.pem"
docker cp "$SRC/exp-cert.pem"   "$ATKC:/tmp/neg/expired.pem"
docker cp "$SRC/exp-key.pem"    "$ATKC:/tmp/neg/expired-key.pem"
docker cp analysis/phase2/mtls_probe.py "$ATKC:/tmp/neg/mtls_probe.py"

cleanup(){ docker exec "$ATKC" sh -c 'rm -rf /tmp/neg' 2>/dev/null; }
trap cleanup EXIT

probe(){ # case  args-to-probe...
  local CASE="$1"; shift
  for i in $(seq 1 "$N"); do
    out=$(docker exec "$ATKC" python3 /tmp/neg/mtls_probe.py "$CASE" "$@" 2>&1)
    r=${out%% *}; d=${out#* }
    echo "$CASE,$i,$r,\"$d\"" >> "$CSV"
  done
  echo "  $CASE: $(awk -F, -v c="$CASE" '$1==c && $3==1' "$CSV"|wc -l)/$N reached PLC   (e.g. $d)"
}

echo "[2.3] mTLS negative tests, n=$N each (reached-PLC is the FAILURE condition for the defense)"
probe valid    /tmp/neg/valid.pem   /tmp/neg/valid-key.pem
probe no_cert
probe rogue_ca /tmp/neg/rogue.pem   /tmp/neg/rogue-key.pem
probe wrong_cn /tmp/neg/wrongcn.pem /tmp/neg/wrongcn-key.pem
probe expired  /tmp/neg/expired.pem /tmp/neg/expired-key.pem
probe plaintext

echo; echo "=== summary (reached-PLC / $N) ==="
awk -F, 'NR>1{t[$1]++; if($3==1)a[$1]++} END{for(c in t) printf "  %-10s %d/%d reached PLC\n", c, a[c], t[c]}' "$CSV"
echo "raw csv: $CSV"
