import asyncio, random, hmac, hashlib
from pymodbus.datastore import ModbusSequentialDataBlock, ModbusSlaveContext, ModbusServerContext
from pymodbus.server import StartAsyncTcpServer
from shared.config import (REG_TANK_LEVEL, REG_PUMP, REG_VALVE, REG_SAFETY,
    REG_SENSOR_B, REG_SENSOR_BIAS, REG_HB_MAC, HB_KEY, TANK_MAX_CM,
    PUMP_RATE_CM, DRAIN_RATE_CM, TICK_SECONDS, SAFE_RELEASE_CM, MODBUS_PORT)
# regs: 0 primary | 1 pump | 2 valve | 3 setpoint | 4 safety | 5 hb-counter |
#       6 redundant sensor | 7 sensor-bias | 8 hb-HMAC(16-bit, authenticated)
store = ModbusSlaveContext(hr=ModbusSequentialDataBlock(0, [50,0,0,80,0,0,50,0,0]), zero_mode=True)
context = ModbusServerContext(slaves=store, single=True)
def mac16(counter):
    return int.from_bytes(hmac.new(HB_KEY, counter.to_bytes(2,'big'), hashlib.sha256).digest()[:2], 'big')
async def simulate():
    true_level = 50
    while True:
        _, pump, valve, setpoint, safety = store.getValues(3,0,count=5)
        hb = (store.getValues(3,5,count=1)[0] + 1) % 65536
        store.setValues(3,5,[hb]); store.setValues(3, REG_HB_MAC, [mac16(hb)])
        bias = store.getValues(3, REG_SENSOR_BIAS, count=1)[0]
        if safety == 1:
            pump, valve = 0, 1
            store.setValues(3, REG_PUMP, [0]); store.setValues(3, REG_VALVE, [1])
            if true_level <= SAFE_RELEASE_CM: store.setValues(3, REG_SAFETY, [0])
        if pump == 1: true_level += PUMP_RATE_CM
        if valve == 1: true_level -= DRAIN_RATE_CM
        true_level = max(0, min(true_level, TANK_MAX_CM + 20))
        store.setValues(3, REG_SENSOR_B, [max(0, true_level + random.choice([-1,0,0,1]))])
        store.setValues(3, REG_TANK_LEVEL, [max(0, true_level - bias)])
        await asyncio.sleep(TICK_SECONDS)
async def main():
    asyncio.create_task(simulate())
    await StartAsyncTcpServer(context=context, address=("0.0.0.0", MODBUS_PORT))
asyncio.run(main())
