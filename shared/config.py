import os
PLC_IP = "172.20.0.10"
HMI_IP = "172.20.0.20"
ATTACKER_IP = "172.20.0.30"
MODBUS_PORT = 502
REG_TANK_LEVEL = 0
REG_PUMP = 1
REG_VALVE = 2
REG_HIGH_SETPOINT = 3
TANK_MAX_CM = 100
PUMP_RATE_CM = int(os.environ.get("PUMP_RATE_CM") or 2)
DRAIN_RATE_CM = int(os.environ.get("DRAIN_RATE_CM") or 1)
TICK_SECONDS = 1
REG_SAFETY = 4
SAFE_RELEASE_CM = 70
REG_SENSOR_B = 6
REG_SENSOR_BIAS = 7
SENSOR_MARGIN = 5
REG_HB_MAC = 8
HB_KEY = b"ics-lab-hb-key"
# Interlock heartbeat: the external safety watchdog refreshes this register every
# poll. If the PLC sees it go stale for longer than INTERLOCK_STALE_S (watchdog
# killed or its link cut), the PLC fail-safes (pump off, valve open). Enabled at
# the PLC with env INTERLOCK_FAILSAFE=1.
REG_INTERLOCK_HB = 9
INTERLOCK_STALE_S = 2.0
