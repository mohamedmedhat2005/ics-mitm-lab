#!/usr/bin/env python3
"""Phase 2.8 TLS identity probe (runs inside the attacker container).
Tries to reach the PLC THROUGH the chain stunnel server (TLS entry point) with a
given client identity, then issues a Modbus FC3 read and reports whether a valid
reply came back ("reached-PLC") or the attempt was rejected.

argv: <server_ip> <port> <mode>
  mode = nocert | rogue | wrongcn | hmi     (cert material under /tmp/c28/)
Prints one line: RESULT=<reached|rejected> detail=<...>
"""
import sys, ssl, socket

SRV, PORT, MODE = sys.argv[1], int(sys.argv[2]), sys.argv[3]
CB = "/tmp/c28"
CA = f"{CB}/ca.pem"
CERT = {"rogue": f"{CB}/rogue.pem", "wrongcn": f"{CB}/wrongcn.pem", "hmi": f"{CB}/hmi.pem"}

# FC3 read holding registers 0..1 (unit 1), tid=1
REQ = bytes.fromhex("000100000006010300000001")


def main():
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.check_hostname = False            # we are the attacker; we don't verify the server name
    ctx.verify_mode = ssl.CERT_NONE       # accept whatever server cert; we test the SERVER's checks
    try:
        ctx.load_verify_locations(CA)
    except Exception:
        pass
    if MODE != "nocert":
        try:
            ctx.load_cert_chain(CERT[MODE])
        except Exception as e:
            print(f"RESULT=rejected detail=cert_load_failed:{e}"); return
    try:
        raw = socket.create_connection((SRV, PORT), timeout=6)
    except Exception as e:
        print(f"RESULT=rejected detail=tcp_fail:{e}"); return
    try:
        s = ctx.wrap_socket(raw, server_hostname=None)
    except Exception as e:
        print(f"RESULT=rejected detail=tls_handshake_fail:{type(e).__name__}"); return
    try:
        s.settimeout(6); s.sendall(REQ)
        resp = s.recv(256)
        if len(resp) >= 9 and resp[7] == 0x03:
            print(f"RESULT=reached detail=modbus_reply_{resp[:9].hex()}")
        elif not resp:
            print("RESULT=rejected detail=closed_no_reply")
        else:
            print(f"RESULT=rejected detail=nonmodbus_{resp[:9].hex()}")
    except Exception as e:
        print(f"RESULT=rejected detail=after_tls:{type(e).__name__}")
    finally:
        try: s.close()
        except Exception: pass


if __name__ == "__main__":
    main()
