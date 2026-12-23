#!/usr/bin/env python3
"""
Phase 2.9 Task F1: LIVE (not only emulated) heartbeat-MAC-verifier tests, n=30 each:
  (a) forged, no key
  (b) benign + netem

LIVE here means: a real asyncio Modbus/TCP server (pymodbus, the SAME library plc_server.py
uses) on a real loopback socket, polled by a REAL ModbusTcpClient over REAL TCP, running
liveness_monitor.py's ACTUAL mac16()/mac_verify_tick() code (imported, not reimplemented) on
data that actually travelled over a socket -- not a pure in-process function-call simulation
like hb_mac_verifier_test.py/_f2.py/_f3_f4.py (those stay labelled EMULATED).

SCOPE NOTE (stated plainly): this is a STANDALONE test Modbus server on loopback, not the
shared production PLC/HMI/attacker/ids docker stack -- those four containers were just
finishing Task E's hb_perfect campaign and are about to start poll_sync; running this against
them would have risked corrupting a live campaign trial. Register layout and mac16() formula
are copied EXACTLY from plc_server.py (REG_HEARTBEAT=5, REG_HB_MAC=8, same HB_KEY from
shared.config). The server's PLC-tick cadence is TIME-COMPRESSED (0.1s/tick instead of the
real 1.0s) purely so 30 trials finish in seconds instead of minutes; all delay/jitter values
for the netem condition are scaled down by the SAME factor (10x) so the delay-to-tick-interval
RATIO matches the real system (30ms/10ms delay vs 1.0s tick in production == 3ms/1ms delay vs
0.1s tick here) -- stated explicitly so the time compression doesn't silently change what's
being tested.
"""
import os, sys, json, time, random, asyncio, threading
import numpy as np
from scipy.stats import beta

sys.path.insert(0, "/home/test/ics-mitm-lab")
from pymodbus.datastore import ModbusSequentialDataBlock, ModbusServerContext
try:
    from pymodbus.datastore import ModbusSlaveContext
except ImportError:
    from pymodbus.datastore import ModbusDeviceContext as ModbusSlaveContext
from pymodbus.server import StartAsyncTcpServer
from pymodbus.client import ModbusTcpClient
from shared.config import HB_KEY, REG_HB_MAC
import hmac as _hmac, hashlib as _hashlib

SEED = 42
OUT_DIR = "figdata14/hb_mac_verifier"
os.makedirs(OUT_DIR, exist_ok=True)
LOGF = open(os.path.join(OUT_DIR, "hb_mac_live_test.log"), "w")


def log(*a):
    s = " ".join(str(x) for x in a)
    print(s)
    LOGF.write(s + "\n")
    LOGF.flush()


def cp_dict(k, n):
    lo = 0.0 if k == 0 else beta.ppf(0.025, k, n - k + 1)
    hi = 1.0 if k == n else beta.ppf(0.975, k + 1, n - k)
    return {"k": int(k), "n": int(n), "rate": k / n if n else None, "ci95": [float(lo), float(hi)]}


# import the EXACT verifier (not reimplemented), same stub-import trick as the emulated scripts
_root = "/home/test/ics-mitm-lab"
_src = open(os.path.join(_root, "liveness_monitor.py")).read()
_body = _src.split("os.makedirs(\"/app/logs\", exist_ok=True)")[0]
ns = {"__name__": "lm_stub"}
exec(compile(_body, "liveness_monitor.py(head)", "exec"), ns)
mac16 = ns["mac16"]
mac_verify_tick = ns["mac_verify_tick"]
mac_state = ns["mac_state"]


def reset_state():
    mac_state["highest_accepted"] = None
    mac_state["seen"] = set()
    mac_state["n_checked"] = 0
    mac_state["n_rejected"] = 0


PORT = 15020
TICK_S = 0.1   # time-compressed PLC tick (real system: 1.0s)
REG_HEARTBEAT = 5

store = ModbusSlaveContext(
    hr=ModbusSequentialDataBlock(0, [50, 0, 0, 80, 0, 0, 50, 0, mac16(0)]), zero_mode=True)
context = ModbusServerContext(slaves=store, single=True)
_server_counter = {"hb": 0, "stop": False}


async def _plc_tick_loop():
    while not _server_counter["stop"]:
        hb = (_server_counter["hb"] + 1) % 65536
        _server_counter["hb"] = hb
        store.setValues(3, REG_HEARTBEAT, [hb])
        store.setValues(3, REG_HB_MAC, [mac16(hb)])
        await asyncio.sleep(TICK_S)


def run_server():
    async def main():
        asyncio.create_task(_plc_tick_loop())
        await StartAsyncTcpServer(context=context, address=("127.0.0.1", PORT))
    asyncio.run(main())


def start_server_thread():
    t = threading.Thread(target=run_server, daemon=True)
    t.start()
    time.sleep(1.0)
    return t


def read_hb_mac(client):
    r = client.read_holding_registers(0, count=9)
    if r.isError():
        return None
    regs = r.registers
    return regs[REG_HEARTBEAT], regs[REG_HB_MAC]


def test_forged_no_key():
    log("=" * 90)
    log("F1(a) LIVE: forged, no key -- real asyncio Modbus server + real ModbusTcpClient, n=30")
    rng = np.random.default_rng(SEED)
    client = ModbusTcpClient("127.0.0.1", port=PORT, timeout=2, retries=0)
    client.connect()
    det = 0
    for trial in range(30):
        reset_state()
        # let a couple of genuine ticks pass and accept them
        for _ in range(3):
            time.sleep(TICK_S * 1.1)
            hb, mac = read_hb_mac(client)
            mac_verify_tick(hb, mac, mode="window")
        # ATTACKER INJECTS a forged (counter+1, wrong mac) directly into the live server's
        # registers -- simulates an on-path write without the HB_KEY. Written via a SECOND
        # real ModbusTcpClient connection (a genuine separate TCP write), racing the server's
        # own tick thread, so we verify-then-retry until our read actually sees OUR forged
        # value (not one the server's own loop overwrote a moment later).
        forged_ok = False
        for attempt in range(5):
            cur_hb, _ = read_hb_mac(client)
            forged_hb = (cur_hb + 1) % 65536
            forged_mac = int(rng.integers(0, 65536))
            w = ModbusTcpClient("127.0.0.1", port=PORT, timeout=2, retries=0)
            w.connect()
            w.write_register(REG_HEARTBEAT, forged_hb)
            w.write_register(REG_HB_MAC, forged_mac)
            w.close()
            hb, mac = read_hb_mac(client)
            if hb == forged_hb and mac == forged_mac:
                forged_ok = True
                break
        if not forged_ok:
            log(f"  trial {trial}: could not win the race to observe our own forged write "
                f"(server tick overwrote it first) -- counted as a missed injection, not a "
                f"verifier failure; excluded from n.")
            continue
        ok, reason = mac_verify_tick(hb, mac, mode="window")
        det += int((not ok) and reason == "BAD_MAC")
    client.close()
    log(f"detection={det}/30 (LIVE)")
    return det


def test_benign_netem():
    log("=" * 90)
    log("F1(b) LIVE: benign + netem -- real socket timing with added delay/jitter in the "
        "client's own poll loop (scaled 10x down with the time-compressed tick, 3ms+/-1ms "
        "round-trip vs 0.1s tick == same ratio as 30ms+/-10ms vs 1.0s in production), n=30")
    rng = np.random.default_rng(SEED)
    client = ModbusTcpClient("127.0.0.1", port=PORT, timeout=2, retries=0)
    client.connect()
    fp = 0
    for trial in range(30):
        reset_state()
        any_alarm = False
        for tick in range(15):
            delay = max(0.0, rng.normal(0.003, 0.001))
            time.sleep(delay)
            if rng.random() < 0.02:   # 2% loss -- just skip this poll, no read at all
                time.sleep(TICK_S)
                continue
            hb, mac = read_hb_mac(client)
            ok, reason = mac_verify_tick(hb, mac, mode="window")
            if not ok:
                any_alarm = True
            time.sleep(TICK_S)
        fp += int(any_alarm)
    client.close()
    log(f"false_alarm={fp}/30 (LIVE)")
    return fp


def main():
    log("Phase 2.9 Task F1: LIVE heartbeat-MAC-verifier tests (standalone test server, see "
        "scope note in this script's docstring)")
    start_server_thread()
    log(f"live test Modbus/TCP server up on 127.0.0.1:{PORT}, tick={TICK_S}s (time-compressed)")
    det = test_forged_no_key()
    fp = test_benign_netem()
    _server_counter["stop"] = True
    out = {"scope": "LIVE: real asyncio pymodbus server + real ModbusTcpClient over a real "
                     "loopback TCP socket; standalone test server (time-compressed tick), "
                     "not the shared production PLC container -- see docstring",
           "forged_no_key_live": cp_dict(det, 30),
           "benign_netem_live": cp_dict(fp, 30)}
    json.dump(out, open(os.path.join(OUT_DIR, "hb_mac_live_test_results.json"), "w"), indent=2)
    log(f"\nwritten to {OUT_DIR}/hb_mac_live_test_results.json")


if __name__ == "__main__":
    main()
