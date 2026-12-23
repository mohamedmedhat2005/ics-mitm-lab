#!/usr/bin/env python3
"""Phase 2.3 helper - runs INSIDE the attacker container.
Try to reach the PLC through the mTLS tunnel (mtls-server:5443 -> plc:502) with
a given client credential. Ground truth: did a Modbus FC3 reply (bytes 01 03 02)
come back. Prints: <reached:0|1> <detail>.
Usage: mtls_probe.py <case> [cert.pem key.pem] | plaintext
"""
import sys, socket, ssl

HOST, PORT = "mtls-server", 5443
# MBAP+PDU: read holding reg0 qty1
FRAME = bytes.fromhex("000100000006010300000001")
REPLY_SIG = bytes.fromhex("010302")  # unit=01 fc=03 bytecount=02


def reached(sock):
    sock.settimeout(5)
    sock.sendall(FRAME)
    data = sock.recv(256)
    return REPLY_SIG in data, data.hex()


def main():
    case = sys.argv[1]
    try:
        raw = socket.create_connection((HOST, PORT), timeout=5)
        if case == "plaintext":
            ok, hexd = reached(raw)
            print(f"{1 if ok else 0} plaintext_resp={hexd[:40]}")
            return
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE  # we don't verify the server; the SERVER verifies US
        if len(sys.argv) >= 4:
            ctx.load_cert_chain(certfile=sys.argv[2], keyfile=sys.argv[3])
        s = ctx.wrap_socket(raw, server_hostname=HOST)
        ok, hexd = reached(s)
        print(f"{1 if ok else 0} handshake_ok resp={hexd[:40]}")
    except Exception as e:
        print(f"0 {type(e).__name__}:{str(e)[:80]}")


if __name__ == "__main__":
    main()
