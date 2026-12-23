import sys; sys.path.insert(0, "/app")
import os, time, datetime
from pymodbus.client import ModbusTcpClient
from shared.config import (PLC_IP, MODBUS_PORT, REG_TANK_LEVEL, REG_SENSOR_B,
                           REG_SAFETY, TANK_MAX_CM, SENSOR_MARGIN, REG_INTERLOCK_HB)
# ARM G, STEP 2: identical trip condition to defense/watchdog.py
# (safe_level >= SAFETY_LIMIT AND pump == 1), but logs the level and the pump value
# it saw at EVERY poll to POLLLOG, so the aliasing between the ~0.5029 s poll period and
# the ~0.5031 s pump toggle is recorded. defense/watchdog.py itself is NOT modified.
POLLLOG = os.environ.get("POLLLOG", "/tmp/ilog.csv")
os.makedirs("/app/logs", exist_ok=True)
SAFETY_LIMIT = TANK_MAX_CM - 5
client = ModbusTcpClient(PLC_IP, port=MODBUS_PORT); client.connect()
print("[*] Watchdog INTERLOCK_MODE=g (level>=95 AND pump==1), per-poll logged", flush=True)
pf = open(POLLLOG, "w"); pf.write("wall_ts,level,pump,tripped\n"); pf.flush()
tripped = False
ihb = 0
while True:
    ihb = (ihb + 1) % 65536
    try:
        client.write_register(REG_INTERLOCK_HB, ihb)
    except Exception:
        pass
    regs = client.read_holding_registers(0, count=7).registers
    primary, pump, redundant = regs[0], regs[1], regs[6]
    ts = datetime.datetime.now().isoformat()
    if abs(primary - redundant) > SENSOR_MARGIN:
        msg = f"{ts}  WATCHDOG  SENSOR TAMPER: primary={primary} redundant={redundant} (diverge>{SENSOR_MARGIN})"
        print(msg, flush=True); open("/app/logs/watchdog.log","a").write(msg+"\n")
    safe_level = max(primary, redundant)
    if safe_level >= SAFETY_LIMIT and pump == 1 and not tripped:
        client.write_register(REG_SAFETY, 1); tripped = True
        msg = f"{ts}  WATCHDOG  SAFETY TRIP (redundant) safe_level={safe_level} (primary={primary})"
        print(msg, flush=True); open("/app/logs/watchdog.log","a").write(msg+"\n")
    if safe_level < SAFETY_LIMIT: tripped = False
    pf.write(f"{ts},{safe_level},{pump},{int(tripped)}\n"); pf.flush()
    time.sleep(0.5)
