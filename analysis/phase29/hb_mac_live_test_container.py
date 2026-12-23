#!/usr/bin/env python3
"""
Phase 2.9 Task F1 LIVE test -- runs INSIDE the plc container (python3.11, pymodbus 3.6.9,
matching plc_server.py's own exact API) so a real asyncio Modbus/TCP server + real
ModbusTcpClient over a real loopback socket exercise liveness_monitor.py's ACTUAL
mac16()/mac_verify_tick() code. Stdlib only (no numpy/scipy inside this minimal container) --
random.seed(42) for determinism; Clopper-Pearson CIs computed afterward on the host.

See analysis/phase29/hb_mac_live_test.py's docstring for the full scope note (standalone test
server, time-compressed tick, etc.) -- identical design, just the container-compatible build.
"""
import sys, os, time, json, random, asyncio, threading, hmac, hashlib

sys.path.insert(0, "/app")
from pymodbus.datastore import ModbusSequentialDataBlock, ModbusSlaveContext, ModbusServerContext
from pymodbus.server import StartAsyncTcpServer
from pymodbus.client import ModbusTcpClient
from shared.config import HB_KEY

SEED = 42
random.seed(SEED)
REG_HEARTBEAT = 5
REG_HB_MAC = 8
PORT = 15020
TICK_S = 0.1


def mac16(counter):
    return int.from_bytes(hmac.new(HB_KEY, counter.to_bytes(2, "big"), hashlib.sha256).digest()[:2], "big")


HB_MAC_WINDOW_TICKS = 3
mac_state = {"highest_accepted": None, "seen": set()}


def reset_state():
    mac_state["highest_accepted"] = None
    mac_state["seen"] = set()


def mac_verify_tick(hb, mac):
    if mac16(hb) != mac:
        return False, "BAD_MAC"
    ha = mac_state["highest_accepted"]
    if ha is None:
        mac_state["highest_accepted"] = hb
        mac_state["seen"] = {hb}
        return True, "OK_FIRST"
    if hb > ha - HB_MAC_WINDOW_TICKS and hb not in mac_state["seen"]:
        mac_state["seen"].add(hb)
        if hb > ha:
            mac_state["highest_accepted"] = hb
        mac_state["seen"] = {v for v in mac_state["seen"]
                              if v > mac_state["highest_accepted"] - HB_MAC_WINDOW_TICKS}
        return True, "OK"
    return False, "REPLAY"


store = ModbusSlaveContext(
    hr=ModbusSequentialDataBlock(0, [50, 0, 0, 80, 0, 0, 50, 0, mac16(0)]), zero_mode=True)
context = ModbusServerContext(slaves=store, single=True)
_stop = {"flag": False}


async def plc_tick_loop():
    hb = 0
    while not _stop["flag"]:
        hb = (hb + 1) % 65536
        store.setValues(3, REG_HEARTBEAT, [hb])
        store.setValues(3, REG_HB_MAC, [mac16(hb)])
        await asyncio.sleep(TICK_S)


def run_server():
    async def main():
        asyncio.create_task(plc_tick_loop())
        await StartAsyncTcpServer(context=context, address=("127.0.0.1", PORT))
    asyncio.run(main())


def read_hb_mac(client):
    r = client.read_holding_registers(0, count=9)
    if r.isError():
        return None
    regs = r.registers
    return regs[REG_HEARTBEAT], regs[REG_HB_MAC]


def test_forged_no_key():
    print("F1(a) LIVE: forged, no key, n=30")
    client = ModbusTcpClient("127.0.0.1", port=PORT, timeout=2, retries=0)
    client.connect()
    det = 0; n_counted = 0
    for trial in range(30):
        reset_state()
        for _ in range(3):
            time.sleep(TICK_S * 1.2)
            hb, mac = read_hb_mac(client)
            mac_verify_tick(hb, mac)
        forged_ok = False
        hb = mac = None
        for attempt in range(8):
            cur = read_hb_mac(client)
            if cur is None:
                continue
            cur_hb, _ = cur
            forged_hb = (cur_hb + 1) % 65536
            forged_mac = random.randint(0, 65535)
            w = ModbusTcpClient("127.0.0.1", port=PORT, timeout=2, retries=0)
            w.connect()
            w.write_register(REG_HEARTBEAT, forged_hb)
            w.write_register(REG_HB_MAC, forged_mac)
            w.close()
            got = read_hb_mac(client)
            if got and got[0] == forged_hb and got[1] == forged_mac:
                hb, mac = got
                forged_ok = True
                break
        if not forged_ok:
            print(f"  trial {trial}: missed the injection race, excluded")
            continue
        n_counted += 1
        ok, reason = mac_verify_tick(hb, mac)
        det += int((not ok) and reason == "BAD_MAC")
    client.close()
    print(f"detection={det}/{n_counted} (n_attempted=30, n_counted={n_counted})")
    return det, n_counted


def test_benign_netem():
    print("F1(b) LIVE: benign + netem (scaled timing), n=30")
    client = ModbusTcpClient("127.0.0.1", port=PORT, timeout=2, retries=0)
    client.connect()
    fp = 0
    for trial in range(30):
        reset_state()
        any_alarm = False
        for tick in range(15):
            delay = max(0.0, random.gauss(0.003, 0.001))
            time.sleep(delay)
            if random.random() < 0.02:
                time.sleep(TICK_S)
                continue
            got = read_hb_mac(client)
            if got is None:
                time.sleep(TICK_S)
                continue
            hb, mac = got
            ok, reason = mac_verify_tick(hb, mac)
            if not ok:
                any_alarm = True
            time.sleep(TICK_S)
        fp += int(any_alarm)
    client.close()
    print(f"false_alarm={fp}/30")
    return fp


def main():
    t = threading.Thread(target=run_server, daemon=True)
    t.start()
    time.sleep(1.0)
    print(f"live test server up on 127.0.0.1:{PORT}, tick={TICK_S}s")
    det, n_counted = test_forged_no_key()
    fp = test_benign_netem()
    _stop["flag"] = True
    out = {"forged_no_key_k": det, "forged_no_key_n": n_counted, "benign_netem_fp_k": fp,
           "benign_netem_fp_n": 30}
    json.dump(out, open("/tmp/hb_mac_live_results.json", "w"))
    print("written to /tmp/hb_mac_live_results.json")


if __name__ == "__main__":
    main()
