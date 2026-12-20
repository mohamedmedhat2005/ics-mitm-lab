#!/usr/bin/env python3
"""Resilient operator control loop for Phase 2.7 data collection.

Drives the tank toward its setpoint (pump on below setpoint, off above) the way the
baked HMI loop does, but NEVER crashes: every Modbus error is caught and retried, so
the loop survives PLC restarts, netem loss, and ARP-MITM disruption. Run it inside the
HMI container (its reads/writes are therefore ARP-intercepted during an attack, exactly
like a real operator). It is the benign process dynamics the collector records.
"""
import sys, time
sys.path.insert(0, "/app")
from pymodbus.client import ModbusTcpClient
from shared.config import PLC_IP, MODBUS_PORT, REG_TANK_LEVEL, REG_PUMP, REG_VALVE

HOST = PLC_IP
client = None


def ensure():
    global client
    if client is None:
        client = ModbusTcpClient(HOST, port=MODBUS_PORT, timeout=1.0, retries=0)
    if not client.connected:
        client.connect()
    return client.connected


while True:
    try:
        if not ensure():
            time.sleep(0.5); continue
        r = client.read_holding_registers(REG_TANK_LEVEL, count=4)
        if r.isError():
            time.sleep(0.5); continue
        level, pump, valve, setpoint = r.registers
        want_pump = 1 if level < setpoint else 0
        if pump != want_pump:
            client.write_register(REG_PUMP, want_pump)
        if valve != 0 and want_pump:
            client.write_register(REG_VALVE, 0)
        time.sleep(1.0)
    except Exception:
        try:
            if client:
                client.close()
        except Exception:
            pass
        client = None
        time.sleep(0.5)
