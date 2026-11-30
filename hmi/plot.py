import sys, time
sys.path.insert(0, "/app")
import matplotlib
matplotlib.use("TkAgg")
import matplotlib.pyplot as plt
from matplotlib.animation import FuncAnimation
from pymodbus.client import ModbusTcpClient
from shared.config import PLC_IP, MODBUS_PORT, REG_TANK_LEVEL, TANK_MAX_CM

client = ModbusTcpClient(PLC_IP, port=MODBUS_PORT)
client.connect()
xs, ys = [], []
fig, ax = plt.subplots()

def update(frame):
    lvl = client.read_holding_registers(REG_TANK_LEVEL, count=1).registers[0]
    xs.append(frame)
    ys.append(lvl)
    ax.clear()
    ax.axhline(TANK_MAX_CM, color="red", linestyle="--", label="overflow limit")
    ax.plot(xs[-60:], ys[-60:], color="tab:blue", label="tank level")
    ax.set_ylim(0, TANK_MAX_CM + 40)
    ax.set_xlabel("time (s)")
    ax.set_ylabel("level (cm)")
    ax.set_title("Water Tank Level - ICS MitM Demo")
    ax.legend(loc="upper left")

ani = FuncAnimation(fig, update, interval=1000, cache_frame_data=False)
plt.show()
