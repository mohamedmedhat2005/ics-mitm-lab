import asyncio, random, hmac, hashlib, os, time
from pymodbus.datastore import ModbusSequentialDataBlock, ModbusSlaveContext, ModbusServerContext
from pymodbus.server import StartAsyncTcpServer
from shared.config import (REG_TANK_LEVEL, REG_PUMP, REG_VALVE, REG_SAFETY,
    REG_SENSOR_B, REG_SENSOR_BIAS, REG_HB_MAC, HB_KEY, TANK_MAX_CM,
    PUMP_RATE_CM, DRAIN_RATE_CM, TICK_SECONDS, SAFE_RELEASE_CM, MODBUS_PORT,
    REG_INTERLOCK_HB, INTERLOCK_STALE_S)
# regs: 0 primary | 1 pump | 2 valve | 3 setpoint | 4 safety | 5 hb-counter |
#       6 redundant sensor | 7 sensor-bias | 8 hb-HMAC(16-bit, authenticated) |
#       9 interlock heartbeat (refreshed by the external safety watchdog)
INTERLOCK_FAILSAFE = os.environ.get("INTERLOCK_FAILSAFE", "0") == "1"
store = ModbusSlaveContext(hr=ModbusSequentialDataBlock(0, [50,0,0,80,0,0,50,0,0,0]), zero_mode=True)
context = ModbusServerContext(slaves=store, single=True)
def mac16(counter):
    return int.from_bytes(hmac.new(HB_KEY, counter.to_bytes(2,'big'), hashlib.sha256).digest()[:2], 'big')
async def simulate():
    true_level = 50
    last_ihb = store.getValues(3, REG_INTERLOCK_HB, count=1)[0]
    last_ihb_change = time.monotonic()
    ihb_armed = False
    while True:
        _, pump, valve, setpoint, safety = store.getValues(3,0,count=5)
        hb = (store.getValues(3,5,count=1)[0] + 1) % 65536
        store.setValues(3,5,[hb]); store.setValues(3, REG_HB_MAC, [mac16(hb)])
        bias = store.getValues(3, REG_SENSOR_BIAS, count=1)[0]
        # SIS loss-of-signal fail-safe: the external safety watchdog must refresh
        # REG_INTERLOCK_HB at least every INTERLOCK_STALE_S. If it goes stale
        # (watchdog killed or its link cut) the PLC forces a safe state on its own.
        # Armed only after the first heartbeat is seen, so the PLC does not
        # fail-safe before the watchdog has ever connected.
        failsafe_active = False
        if INTERLOCK_FAILSAFE:
            ihb = store.getValues(3, REG_INTERLOCK_HB, count=1)[0]
            now = time.monotonic()
            if ihb != last_ihb:
                last_ihb = ihb; last_ihb_change = now; ihb_armed = True
            failsafe_active = ihb_armed and (now - last_ihb_change) > INTERLOCK_STALE_S
            if failsafe_active:
                pump, valve = 0, 1
                store.setValues(3, REG_PUMP, [0]); store.setValues(3, REG_VALVE, [1])
                store.setValues(3, REG_SAFETY, [1])
        if safety == 1:
            pump, valve = 0, 1
            store.setValues(3, REG_PUMP, [0]); store.setValues(3, REG_VALVE, [1])
            # Hold the trip while the interlock heartbeat is stale: do NOT release
            # at SAFE_RELEASE_CM, or the attacker could force the pump on again
            # after the level drops and nothing would re-trip. Release only once
            # the watchdog signal is fresh again.
            if true_level <= SAFE_RELEASE_CM and not failsafe_active:
                store.setValues(3, REG_SAFETY, [0])
        if pump == 1: true_level += PUMP_RATE_CM
        if valve == 1: true_level -= DRAIN_RATE_CM
        true_level = max(0, min(true_level, TANK_MAX_CM + 20))
        store.setValues(3, REG_SENSOR_B, [max(0, true_level + random.choice([-(_n:=int(os.environ.get("PLC_NOISE_CM") or 1)),0,0,_n]))])
        store.setValues(3, REG_TANK_LEVEL, [max(0, true_level - bias)])
        await asyncio.sleep(TICK_SECONDS)
async def main():
    asyncio.create_task(simulate())
    await StartAsyncTcpServer(context=context, address=("0.0.0.0", MODBUS_PORT))
asyncio.run(main())
