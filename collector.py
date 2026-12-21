#!/usr/bin/env python3
"""
ICS data-acquisition logger for the Modbus/TCP refinery testbed.

Polls the PLC holding registers at a fixed rate and appends one labelled,
timestamped row per sample to a CSV — the dataset for the Layer-8
anomaly-detection model.

Register map (holding registers, address 0..6):
    0 level            4 safety latch
    1 pump             5 heartbeat
    2 valve            6 redundant sensor (independent / ground-truth level)
    3 setpoint

Two ways to run it:

  REAL (on the testbed) -- reads the live PLC over Modbus/TCP:
    # normal session
    python3 collector.py --host 172.20.0.10 --label 0 \
        --session normal_1 --duration 120 --out dataset.csv
    # attack session -- trigger your attack in another terminal, then:
    python3 collector.py --host 172.20.0.10 --label 1 \
        --session attack_1 --duration 120 --out dataset.csv \
        --attack-start 20 --attack-end 110

  MOCK (no testbed needed, for pipeline testing only) -- synthesises data:
    python3 collector.py --mock --label 0 --session normal_1 --duration 120 --out dataset.csv
    python3 collector.py --mock --attack-type adaptive --label 1 \
        --session attack_1 --duration 120 --out dataset.csv --attack-start 20 --attack-end 110

Monitoring vantage (REAL mode): point --host at the telemetry stream you want the
model to watch. reg6 (redundant sensor) is read independently, so the residual
reg0-reg6 stays a strong attack signal regardless of which reg0 the attacker spoofs.
"""
import argparse, csv, os, sys, time, random, math

COLUMNS = ["ts_epoch", "iso_time", "session", "t_rel",
           "level", "pump", "valve", "setpoint", "latch", "heartbeat", "redundant", "label"]

try:
    from pymodbus.client import ModbusTcpClient
except Exception:
    ModbusTcpClient = None


def read_real(client, unit):
    """Return [level,pump,valve,setpoint,latch,heartbeat,redundant] or None.

    Reads the SAME request shapes the HMI and liveness monitor use, so when this
    runs INSIDE the hmi container (its traffic is ARP-poisoned) the attacker's
    paired replay applies to the operator-visible registers:
      * reg0 count=4  -> level,pump,valve,setpoint  (spoofed during attack)
      * reg5 count=1  -> heartbeat                   (spoofed; forged if adaptive)
      * reg6 count=1  -> redundant sensor            (UNlearned request -> real)
      * reg4 count=1  -> safety latch
    The reported-vs-redundant gap (level - redundant) is therefore the signal.
    """
    # reg0 count=6 == the data-liveness monitor's exact request, which the
    # attacker learns and replays -> this read returns the SPOOFED operator view
    # (level,pump,valve,setpoint,latch,heartbeat). reg6 is an unlearned request,
    # so it passes through untouched -> the REAL redundant sensor.
    r1 = client.read_holding_registers(address=0, count=6, slave=unit)  # spoofed operator view
    r2 = client.read_holding_registers(address=6, count=1, slave=unit)  # redundant (real)
    if any(r is None or r.isError() for r in (r1, r2)):
        return None
    level, pump, valve, setpoint, latch, heartbeat = r1.registers
    return [level, pump, valve, setpoint, latch, heartbeat, r2.registers[0]]


class MockPLC:
    """Synthesises register values for pipeline testing (not a substitute for real data)."""
    def __init__(self, attack_type="naive"):
        self.level = 60.0
        self.setpoint = 70.0
        self.pump = 0
        self.valve = 0
        self.hb = 100
        self.attack_type = attack_type
        self.frozen_level = None
        self.frozen_hb = None

    def step(self, dt, under_attack):
        # --- true physics (always advances) ---
        target = self.setpoint if not under_attack else 130.0  # attack forces overfill
        self.pump = 1 if self.level < target else 0
        rate = 2.0 if self.pump else -0.3
        self.level += rate * dt + random.gauss(0, 0.05)
        self.level = max(0.0, min(130.0, self.level))
        self.hb += 1
        redundant = self.level + random.gauss(0, 0.2)   # independent true reading

        if not under_attack:
            self.frozen_level = None
            self.frozen_hb = None
            reported_level = self.level + random.gauss(0, 0.2)
            reported_hb = self.hb
            latch = 0
        else:
            # attacker replays a frozen "safe" level to the operator channel
            if self.frozen_level is None:
                self.frozen_level = self.setpoint + random.gauss(0, 0.3)
                self.frozen_hb = self.hb
            reported_level = self.frozen_level + random.gauss(0, 0.05)
            if self.attack_type == "adaptive":
                self.frozen_hb += 1            # forged advancing heartbeat
                reported_hb = self.frozen_hb
            else:
                reported_hb = self.frozen_hb   # naive: frozen heartbeat
            latch = 1 if redundant >= 95 else 0
        return [int(round(reported_level)), self.pump, self.valve,
                int(self.setpoint), latch, reported_hb % 65536, int(round(redundant))]


def main():
    ap = argparse.ArgumentParser(description="ICS data-acquisition logger")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=502)
    ap.add_argument("--unit", type=int, default=1, help="Modbus slave/unit id")
    ap.add_argument("--label", type=int, default=0, choices=[0, 1], help="session label (0 normal, 1 attack)")
    ap.add_argument("--session", required=True, help="session name, e.g. normal_1 / attack_1")
    ap.add_argument("--duration", type=float, default=120.0, help="seconds")
    ap.add_argument("--rate", type=float, default=5.0, help="samples per second")
    ap.add_argument("--out", default="dataset.csv")
    ap.add_argument("--attack-start", type=float, default=None, help="s; rows inside [start,end] labelled 1")
    ap.add_argument("--attack-end", type=float, default=None)
    ap.add_argument("--mock", action="store_true", help="synthesise data (no testbed)")
    ap.add_argument("--attack-type", default="naive", choices=["naive", "adaptive"], help="mock only")
    args = ap.parse_args()

    period = 1.0 / args.rate
    new_file = not os.path.exists(args.out)

    client = None
    mock = None
    if args.mock:
        mock = MockPLC(args.attack_type)
    else:
        if ModbusTcpClient is None:
            sys.exit("pymodbus not installed. Install it, or use --mock for testing.")
        client = ModbusTcpClient(args.host, port=args.port, timeout=1.0)
        if not client.connect():
            sys.exit(f"could not connect to PLC at {args.host}:{args.port}")

    f = open(args.out, "a", newline="")
    w = csv.writer(f)
    if new_file:
        w.writerow(COLUMNS)

    n, errors = 0, 0
    start = time.perf_counter()
    next_t = start
    try:
        while True:
            now = time.perf_counter()
            t_rel = now - start
            if t_rel >= args.duration:
                break

            # per-row label: window overrides, else session label
            if args.attack_start is not None:
                aend = args.attack_end if args.attack_end is not None else args.duration
                row_label = 1 if (args.attack_start <= t_rel <= aend) else 0
                under_attack = (row_label == 1)
            else:
                row_label = args.label
                under_attack = (args.label == 1)

            if mock is not None:
                regs = mock.step(period, under_attack)
            else:
                regs = read_real(client, args.unit)
                if regs is None:
                    errors += 1
                    regs = ["", "", "", "", "", "", ""]   # keep the row, mark gap

            ts = time.time()
            w.writerow([f"{ts:.3f}", time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(ts)),
                        args.session, f"{t_rel:.3f}"] + regs + [row_label])
            f.flush()  # make each row visible immediately to a concurrent `tail`
            n += 1

            next_t += period
            sleep = next_t - time.perf_counter()
            if sleep > 0:
                time.sleep(sleep)
    except KeyboardInterrupt:
        print("\ninterrupted")
    finally:
        f.close()
        if client is not None:
            client.close()

    print(f"session={args.session} label={args.label} rows={n} errors={errors} -> {args.out}")


if __name__ == "__main__":
    main()
