# ics-mitm-lab — Layered Defense Against Stealthy False-Data Injection on Modbus/TCP

A fully containerized, software-emulated **single-tank oil-refinery ICS testbed** that
reproduces a **stealthy paired-replay false-data-injection (FDI) attack** over Modbus/TCP
and evaluates a **seven-control, defense-in-depth** stack against it — with every result
traceable to a real log.

The whole lab comes up with a single `docker compose up`, and ships with scenario scripts
and an interactive HMI simulator.

> **Research / educational use only.** The testbed runs in an isolated lab and contains no
> real plant equipment. Do not point any component at a production network.

> **Revoked demonstration keys.** Early commits of this repository contain the lab's mTLS
> CA, server, and client private keys (`mtls/certs/*-key.pem`, `client.pem`, `server.pem`).
> They are **demonstration keys for an isolated lab and are now considered revoked and
> permanently compromised.** They must never be reused for anything. Generate your own local
> chain with `repro/gen_certs.sh` (private keys are gitignored and never committed); the
> `HB_KEY` heartbeat value in `shared/config.py` is likewise a public demonstration key, not
> a secret.

---

## Why this exists

Industrial control systems often speak **Modbus/TCP (port 502)** — a 1979 protocol with
**no authentication, no integrity, and no encryption**. An attacker who reaches the control
network can forge an actuator command *and* replay previously valid sensor readings, driving
the process to an unsafe state while the operator's screen still looks normal. A message that
is well-formed and was once valid — merely stale — slips straight past signature-based IDS.

Most papers demonstrate the attack but never implement and measure the defense. This project
builds both, in one reproducible place, and measures them.

---

## The attack

An attacker with an OT foothold performs an **in-line ARP-spoof man-in-the-middle** on the
HMI↔PLC path and runs a **paired replay**:

- **Forged writes → PLC**: pump forced ON, pushing the tank toward overflow.
- **Replayed readings → HMI**: the operator sees a frozen, "safe" level.

Two variants are included:

| Variant | Behaviour |
|---|---|
| **Naive** | Freezes the heartbeat during replay (simple, detectable by freshness checks). |
| **Adaptive** | Forges an advancing heartbeat to defeat the data-liveness check. |

**Stealth, measured:** Zeek (with its Modbus analyzer) and Suricata processed the
669-packet attack capture and raised **0 alerts** — the replayed traffic is all valid frames.

---

## The defense — seven independent controls

| # | Control | Layer | What it does |
|---|---------|-------|--------------|
| 1 | Network segm