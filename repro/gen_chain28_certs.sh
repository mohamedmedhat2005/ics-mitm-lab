#!/bin/sh
# gen_chain28_certs.sh -- regenerate the hardened-chain (Phase 2.8 chain28) client/test
# certificates from the LOCAL demonstration CA produced by repro/gen_certs.sh.
#
# The hardened chain (analysis/phase2/chain28/dc.chain28*.yml) pins the server with
# verify=2 + checkHost=hmi, so the stunnel CLIENT must present a certificate whose
# identity is "hmi" (CN=hmi and subjectAltName DNS:hmi), signed by the SAME CA the
# server trusts (mtls/certs/ca.pem). The server cert and CA are the ones from
# repro/gen_certs.sh (CN=mtls-server, CN=ICS-CA).
#
# These are demonstration certificates for a local lab only. Private keys are never
# committed (.gitignore covers *.pem/*.key/*.csr). Generate them locally before running
# the chain. Do NOT reuse them anywhere.
#
# Usage: repro/gen_chain28_certs.sh [CA_DIR] [OUT_DIR]
#   CA_DIR  : directory holding ca.pem + ca-key.pem (default mtls/certs)
#   OUT_DIR : where to write the chain certs (default analysis/phase2/chain28/certs)
set -eu

CA_DIR="${1:-mtls/certs}"
OUT="${2:-analysis/phase2/chain28/certs}"
DAYS=730
CA="$CA_DIR/ca.pem"
CAKEY="$CA_DIR/ca-key.pem"

[ -f "$CA" ] && [ -f "$CAKEY" ] || { echo "ERROR: $CA / $CAKEY not found; run repro/gen_certs.sh first" >&2; exit 1; }
mkdir -p "$OUT"

# Helper: CA-sign a leaf with a given CN and SAN, emit <name>-key.pem, <name>-cert.pem,
# and the stunnel combined <name>.pem (cert first, then key).
gen_leaf() {  # name  CN  SAN_DNS  signing_ca  signing_cakey
  name="$1"; cn="$2"; san="$3"; sca="$4"; scakey="$5"
  openssl genrsa -out "$OUT/$name-key.pem" 2048
  openssl req -new -key "$OUT/$name-key.pem" -out "$OUT/$name.csr" -subj "/CN=$cn"
  ext="$OUT/$name.ext"; printf 'subjectAltName=DNS:%s\n' "$san" > "$ext"
  openssl x509 -req -in "$OUT/$name.csr" -CA "$sca" -CAkey "$scakey" -CAcreateserial \
    -days "$DAYS" -extfile "$ext" -out "$OUT/$name-cert.pem"
  rm -f "$ext"
  cat "$OUT/$name-cert.pem" "$OUT/$name-key.pem" > "$OUT/$name.pem"
}

echo "[1/3] legit chain client cert: CN=hmi, SAN=DNS:hmi, signed by $CA"
gen_leaf hmi hmi hmi "$CA" "$CAKEY"

echo "[2/3] wrong-identity test cert: CN=attacker, SAN=DNS:attacker, signed by the SAME trusted CA"
echo "      (used to prove checkHost=hmi rejects a correctly-signed but wrong-CN cert)"
gen_leaf wrongcn attacker attacker "$CA" "$CAKEY"

echo "[3/3] rogue-CA test cert: CN=hmi signed by an UNtrusted ROGUE-CA"
echo "      (used to prove verify=2 + CA pinning rejects an unknown issuer)"
openssl genrsa -out "$OUT/rogue-ca-key.pem" 2048
openssl req -x509 -new -key "$OUT/rogue-ca-key.pem" -days "$DAYS" -out "$OUT/rogue-ca.pem" -subj "/CN=ROGUE-CA"
gen_leaf rogue hmi hmi "$OUT/rogue-ca.pem" "$OUT/rogue-ca-key.pem"

echo "done. chain certs in $OUT (hmi.pem is the committed chain's client.pem)."
