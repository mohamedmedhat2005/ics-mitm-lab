import sys, time, csv
sys.path.insert(0, "/app")
from pymodbus.client import ModbusTcpClient
from shared.config import PLC_IP, MODBUS_PORT, REG_PUMP, REG_VALVE
label = sys.argv[1] if len(sys.argv) > 1 else "run"
DURATION = 45
c = ModbusTcpClient(PLC_IP, port=MODBUS_PORT); c.connect()
rows, t0 = [], time.time()
print(f"[*] measuring '{label}' for {DURATION}s (attack: pump forced ON)")
while time.time() - t0 < DURATION:
    c.write_register(REG_PUMP, 1)
    c.write_register(REG_VALVE, 0)
    r = c.read_holding_registers(0, count=5).registers
    t = round(time.time() - t0, 1)
    rows.append((t, r[0], r[4]))
    print(f"  t={t:4.1f}s  level={r[0]:3d}  safety={r[4]}")
    time.sleep(1)
with open(f"/app/metrics_{label}.csv", "w", newline="") as f:
    w = csv.writer(f); w.writerow(["t", "level", "safety"]); w.writerows(rows)
print(f"[*] saved /app/metrics_{label}.csv ({len(rows)} rows)")
