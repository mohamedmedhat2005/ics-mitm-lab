import sys; sys.path.insert(0, "/app")
import os, time, datetime, threading, hmac, hashlib
from pymodbus.client import ModbusTcpClient
from shared.config import PLC_IP, MODBUS_PORT, REG_TANK_LEVEL, REG_HB_MAC, HB_KEY

# ---- Data-liveness (freshness) monitor ----
# Reads the full register block (0..5) over the operator channel, which the
# ARP MITM intercepts. Register 5 is the PLC heartbeat. If the heartbeat does
# not advance for TAU_STALL seconds the channel is stale (a naive replay);
# an adaptive attacker that forges an incrementing heartbeat evades this, which
# is why the independent physics watchdog is retained.
#
# LIVENESS_FIX (env, default 0):
#   0 -> ORIGINAL behaviour. The stall check only runs on a SUCCESSFUL read, so
#        a read failure (PLC down, or an attacker dropping all responses)
#        SUPPRESSES the alarm -- a fail-open weakness.
#   1 -> FAIL-CLOSED. Alarm if there is no successful poll with an advancing
#        heartbeat for TAU_H seconds, read failures included.
REG_HEARTBEAT = 5
TAU_STALL = 4.0          # seconds without a heartbeat advance -> alarm (original)
TAU_H = 4.0              # seconds without a fresh advancing heartbeat -> alarm (fix)
POLL = 1.0
FIX = os.environ.get("LIVENESS_FIX", "0") == "1"

# Phase 2.9 Task F: authenticated-heartbeat verifier with a BOUNDED REPLAY WINDOW, additive
# and independent of FIX/LIVENESS_FIX above (never touches that logic). Gated by env
# HB_MAC_VERIFY=1. When on, the single poll read is widened to also fetch REG_HB_MAC (reg 8,
# plc_server.py's mac16(counter)=HMAC-SHA256(HB_KEY,counter)[:2]) and every (hb,mac) pair is
# checked: (1) MAC must verify under the shared key (catches a forger with no key at all);
# (2) the hb counter must be NEW -- not already in a sliding window of the last
# HB_MAC_WINDOW_TICKS accepted counters, AND not older than
# (highest_accepted - HB_MAC_WINDOW_TICKS). A value inside that trailing window that was never
# itself accepted yet (e.g. an on-path attacker SUPPRESSES the genuine packet for that tick and
# SUBSTITUTES an old captured valid pair instead of merely duplicating an already-delivered
# one) is indistinguishable from legitimate reordering and is ACCEPTED -- a known, stated
# limitation of any bounded window against an on-path suppress-and-substitute attacker (as
# opposed to an off-path duplicate-injection attacker, which this window design does catch
# once the duplicate falls outside its memory or is already marked seen).
MAC_VERIFY = os.environ.get("HB_MAC_VERIFY", "0") == "1"
HB_MAC_WINDOW_TICKS = int(os.environ.get("HB_MAC_WINDOW_TICKS", "3"))
# Phase 2.9 Task F2 (follow-up): the ORIGINAL window check above only tests "is this counter
# within [highest_accepted-WINDOW, highest_accepted] and not already in the seen-set" -- it
# has NO strictly-monotonic ("counter must be greater than the last ACCEPTED one, full stop")
# check, which is exactly why an on-path suppress-and-substitute replay of an old, never-yet-
# delivered-this-run counter slips through: that counter is <= highest_accepted but was never
# marked seen, so the window test alone accepts it. HB_MAC_STRICT_MONOTONIC=1 adds that check
# as an ADDITIONAL, independently togglable gate (does not remove the window logic, so the
# window's benign-reorder tolerance can still be measured/compared): if set, ANY hb that is not
# STRICTLY GREATER than highest_accepted is rejected outright, with no window exception at all.
STRICT_MONOTONIC = os.environ.get("HB_MAC_STRICT_MONOTONIC", "0") == "1"
# Phase 2.9 Task F4 (follow-up): HB_MAC_STRICT_MONOTONIC's "hb must be > highest_accepted,
# full stop" was diagnosed (Task F3) to over-reject: the ONLY way a correctly-modelled TCP
# Modbus client ever sees hb==highest_accepted again (not a replay, not an attack) is two
# polls landing on the same PLC tick (no wraparound/loss artifact involved); strict mode
# alarms on THAT too, which is wasteful. The NON-DECREASING rule below is the fix: reject
# only a genuine DECREASE (hb < highest_accepted -- a real replay of an older message);
# accept hb == highest_accepted silently (a duplicate poll of the same tick -- NOT a replay,
# and deliberately does NOT reset the separate staleness timer, so a genuinely stalled/frozen
# counter is still caught by the ORIGINAL TAU_H=4s liveness rule, unaffected by this at all);
# accept hb > highest_accepted (normal advance, including a skip of >1 e.g. after a dropped
# poll). HB_MAC_MODE env: "window" (original, default), "strict" (F2's >, no exceptions),
# "nondecreasing" (this fix, F4).
MAC_MODE = os.environ.get("HB_MAC_MODE", "strict" if STRICT_MONOTONIC else "window")
COUNT = 9 if MAC_VERIFY else 6


def mac16(counter):
    return int.from_bytes(hmac.new(HB_KEY, counter.to_bytes(2, "big"), hashlib.sha256).digest()[:2], "big")


mac_state = {"highest_accepted": None, "seen": set(), "n_checked": 0, "n_rejected": 0,
             "last_reject_reason": None}


def mac_verify_tick(hb, mac, mode=None):
    if mode is None:
        mode = MAC_MODE
    mac_state["n_checked"] += 1
    if mac16(hb) != mac:
        mac_state["n_rejected"] += 1
        mac_state["last_reject_reason"] = "BAD_MAC"
        return False, "BAD_MAC"
    ha = mac_state["highest_accepted"]
    if ha is None:
        mac_state["highest_accepted"] = hb
        mac_state["seen"] = {hb}
        return True, "OK_FIRST"
    if mode == "nondecreasing":
        if hb < ha:
            mac_state["n_rejected"] += 1
            mac_state["last_reject_reason"] = "REPLAY_DECREASE"
            return False, "REPLAY_DECREASE"
        if hb > ha:
            mac_state["highest_accepted"] = hb
        return True, "OK_NONDECREASING"
    if mode == "strict" and hb <= ha:
        mac_state["n_rejected"] += 1
        mac_state["last_reject_reason"] = "REPLAY_NOT_STRICTLY_GREATER"
        return False, "REPLAY_NOT_STRICTLY_GREATER"
    if hb > ha - HB_MAC_WINDOW_TICKS and hb not in mac_state["seen"]:
        mac_state["seen"].add(hb)
        if hb > ha:
            mac_state["highest_accepted"] = hb
        # prune the seen-set to the current window
        mac_state["seen"] = {v for v in mac_state["seen"]
                              if v > mac_state["highest_accepted"] - HB_MAC_WINDOW_TICKS}
        return True, "OK_REORDER" if hb <= ha else "OK_ADVANCE"
    mac_state["n_rejected"] += 1
    reason = "REPLAY_OUTSIDE_WINDOW" if hb <= ha - HB_MAC_WINDOW_TICKS else "REPLAY_INSIDE_WINDOW_DUP"
    mac_state["last_reject_reason"] = reason
    return False, reason

os.makedirs("/app/logs", exist_ok=True)
def log(msg):
    ts = datetime.datetime.now().isoformat()
    line = f"{ts}  LIVENESS  {msg}"
    print(line, flush=True)
    with open("/app/logs/liveness.log", "a") as f:
        f.write(line + "\n")

# retries=0 so a dropped response returns an error after one timeout instead of
# blocking for retries x timeout.
# TARGET: where to observe the operator channel. Defaults to the PLC directly;
# set to 127.0.0.1 to read through a local stunnel-client tunnel (Phase 2.8 chain).
TARGET = os.environ.get("LIVENESS_TARGET", PLC_IP)
client = ModbusTcpClient(TARGET, port=MODBUS_PORT, timeout=2, retries=0); client.connect()
log(f"monitoring heartbeat (reg {REG_HEARTBEAT}), stall threshold {TAU_STALL}s, fix={'on' if FIX else 'off'}")

# Shared freshness state. The FAIL-CLOSED alarm lives in an independent thread so
# it fires on wall-clock time even if the main read is blocked (a dropping link
# can still stall a sync read past its nominal timeout). The ORIGINAL path
# (FIX=0) is unchanged and runs only in the main loop.
state = {"last_advance": time.time(), "alarmed": False}

def freshness_watchdog():
    while True:
        now = time.time()
        if now - state["last_advance"] >= TAU_H and not state["alarmed"]:
            log(f"ALARM no fresh heartbeat for {now-state['last_advance']:.1f}s (reads failing or frozen) FAIL-CLOSED")
            state["alarmed"] = True
        time.sleep(0.5)

if FIX:
    threading.Thread(target=freshness_watchdog, daemon=True).start()

last_hb = None
last_change = time.time()
while True:
    try:
        res = client.read_holding_registers(REG_TANK_LEVEL, count=COUNT)
        ok = not res.isError()
    except Exception:
        ok, res = False, None
    now = time.time()
    if ok:
        regs = res.registers
        hb = regs[REG_HEARTBEAT]
        level = regs[REG_TANK_LEVEL]
        if last_hb is None or hb != last_hb:
            last_hb = hb
            last_change = now
            state["last_advance"] = now
            if state["alarmed"]:
                log(f"RESUME heartbeat advancing again (hb={hb})")
                state["alarmed"] = False
        elif (not FIX) and now - last_change >= TAU_STALL and not state["alarmed"]:
            log(f"ALARM heartbeat frozen at {hb} for {now-last_change:.1f}s (operator level={level}) STALE CHANNEL")
            state["alarmed"] = True
        if MAC_VERIFY:
            mac = regs[REG_HB_MAC]
            ok_mac, reason = mac_verify_tick(hb, mac)
            if not ok_mac:
                log(f"MAC_VERIFY ALARM hb={hb} mac={mac} reason={reason}")
        log(f"poll level={level} hb={hb} alarmed={state['alarmed']}")
    elif FIX:
        log(f"poll READ_FAIL alarmed={state['alarmed']}")
    time.sleep(POLL)
