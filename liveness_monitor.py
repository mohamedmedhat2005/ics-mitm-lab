import sys; sys.path.insert(0, "/app")
import os, time, datetime
from pymodbus.client import ModbusTcpClient
from shared.config import PLC_IP, MODBUS_PORT, REG_TANK_LEVEL

# ---- Data-liveness (freshness) monitor ----
# Reads the full register block (0..5) over the operator channel, which the
# ARP MITM intercepts. Register 5 is the PLC heartbeat. If the heartbeat does
# not advance for TAU_STALL seconds the channel is stale (a naive replay);
# an adaptive attacker that forges an incrementing heartbeat evades this, which
# is why the independent physics watchdog is retained.
REG_HEARTBEAT = 5
COUNT = 6
TAU_STALL = 4.0          # seconds without a heartbeat advance -> alarm
POLL = 1.0

os.makedirs("/app/logs", exist_ok=True)
def log(msg):
    ts = datetime.datetime.now().isoformat()
    line = f"{ts}  LIVENESS  {msg}"
    print(line, flush=True)
    with open("/app/logs/liveness.log", "a") as f:
        f.write(line + "\n")

client = ModbusTcpClient(PLC_IP, port=MODBUS_PORT); client.connect()
log(f"monitoring heartbeat (reg {REG_HEARTBEAT}), stall threshold {TAU_STALL}s")

last_hb = None
last_change = time.time()
alarmed = False
while True:
    res = client.read_holding_registers(REG_TANK_LEVEL, count=COUNT)
    if not res.isError():
        regs = res.registers
        hb = regs[REG_HEARTBEAT]
        level = regs[REG_TANK_LEVEL]
        now = time.time()
        if last_hb is None or hb != last_hb:
            last_hb = hb
            last_change = now
            if alarmed:
                log(f"RESUME heartbeat advancing again (hb={hb})")
                alarmed = False
        elif now - last_change >= TAU_STALL and not alarmed:
            log(f"ALARM heartbeat frozen at {hb} for {now-last_change:.1f}s (operator level={level}) STALE CHANNEL")
            alarmed = True
        log(f"poll level={level} hb={hb} alarmed={alarmed}")
    time.sleep(POLL)
