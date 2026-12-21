#!/usr/bin/env bash
# Regenerate the mTLS lab CA + server/client cert chain used by mtls/.
# Private keys were intentionally NOT committed (see .gitignore: *.key, *.pem rules
# added after the fact, so historical CA/client/server keys predate them but are
# untracked -- `git ls-files mtls/certs/` lists only the public certs + ca.srl).
# These parameters (CN, 2048-bit RSA, self-signed CA) were reverse-derived from the
# tracked public certs via `openssl x509 -noout -subject -issuer`, not invented.
set -eu
OUT="${1:-mtls/certs}"
mkdir -p "$OUT"
cd "$OUT"

DAYS=730  # original notAfter was ~730 days from generation; adjust if needed

echo "[1/3] CA (self-signed, CN=ICS-CA)"
openssl genrsa -out ca-key.pem 2048
openssl req -x509 -new -key ca-key.pem -days "$DAYS" -out ca.pem -subj "/CN=ICS-CA"

echo "[2/3] server cert (CN=mtls-server)"
openssl genrsa -out server-key.pem 2048
openssl req -new -key server-key.pem -out server.csr -subj "/CN=mtls-server"
openssl x509 -req -in server.csr -CA ca.pem -CAkey ca-key.pem -CAcreateserial \
    -out server-cert.pem -days "$DAYS"
cat server-cert.pem server-key.pem > server.pem

echo "[3/3] client cert (CN=hmi-client)"
openssl genrsa -out client-key.pem 2048
openssl req -new -key client-key.pem -out client.csr -subj "/CN=hmi-client"
openssl x509 -req -in client.csr -CA ca.pem -CAkey ca-key.pem -CAcreateserial \
    -out client-cert.pem -days "$DAYS"
cat client-cert.pem client-key.pem > client.pem

echo "done -> $OUT (ca.pem, server-cert.pem, client-cert.pem are safe to commit;"
echo "        *-key.pem and the combined client.pem/server.pem are NOT -- keep local)"
