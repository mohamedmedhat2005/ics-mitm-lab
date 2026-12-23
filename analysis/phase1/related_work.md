# Phase 1.5 - Related-work comparison

A cell is `yes` only where the paper clearly states/demonstrates it. Evidence from public records; re-verify against the exact cited PDFs.

| paper | paired_replay | process_model | multiple_defenses | measured_latency | adaptive_replay | learned_detector | public_artifacts |
|---|---|---|---|---|---|---|---|
| This work (ics-mitm-lab) | yes | yes | yes | yes | yes | yes | partial |
| Khalifa, ETASR 2026 | no | partial | partial | no | no | no | no |
| Matos et al., WTICG-SBSeg 2026 | no | yes | no | no | no | no | yes |
| Radoglou-Grammatikis et al. 2022 (DNP3 IDS dataset) | no | no | no | no | no | yes | yes |
| Alsabbagh et al., CCNC 2023 (stealthy FCI) | yes | partial | no | no | partial | no | no |
| Dehlaghi-Ghadim et al., ICSSIM 2023 | no | yes | no | no | no | no | yes |

## Evidence per cell

### This work (ics-mitm-lab)
source: this repository
- **paired_replay** = yes: paired request/response replay, fdi_adaptive.py
- **process_model** = yes: tank ODE in plc_server.py; equations analysis/phase1 (1.1)
- **multiple_defenses** = yes: 6 defenses measured in isolation: liveness, interlock, DPI, mTLS, anti-ARP, ML
- **measured_latency** = yes: liveness 4.03s, interlock 0.27s, anti-ARP 1.78s, with 95% CIs (1.2)
- **adaptive_replay** = yes: forged incrementing heartbeat (ADAPTIVE mode); evades liveness 0/30
- **learned_detector** = yes: RF/LR Layer 8, recording-level LORO F1=0.984 (1.3)
- **public_artifacts** = partial: full repo + raw per-trial logs present; public release not yet confirmed

### Khalifa, ETASR 2026
source: https://www.etasr.com/index.php/ETASR/article/view/16126
- **paired_replay** = no: attack phases are recon/actuator-manip/monitoring/setpoint-tamper, not replay
- **process_model** = partial: ModBus_SIM simulated environment; process-model depth not detailed in abstract
- **multiple_defenses** = partial: defense-in-depth MITIGATION (e.g. segmentation), design-level not measured detection
- **measured_latency** = no: reports 100% attack success; no detection-latency metric in record
- **adaptive_replay** = no: not described
- **learned_detector** = no: no learned detector in the record
- **public_artifacts** = no: not stated in record

### Matos et al., WTICG-SBSeg 2026
source: https://sol.sbc.org.br/index.php/sbseg_estendido/article/view/44499 (DOI 10.5753/sbseg_estendido.2026.29307)
- **paired_replay** = no: MitM actuator manipulation + FDI into level registers (operator sees a value differing from the real state); paired request/response replay not described
- **process_model** = yes: Python digital twin of an effluent-treatment plant (OpenPLC + FUXA SCADA, Docker, Modbus TCP)
- **multiple_defenses** = no: single defense: active link-layer bidirectional Gratuitous ARP
- **measured_latency** = no: no detection-latency metric in the record
- **adaptive_replay** = no: not described
- **learned_detector** = no: link-layer ARP defense, no learned detector
- **public_artifacts** = yes: titled an open-source cyber range, built from OpenPLC + FUXA + Python twin

### Radoglou-Grammatikis et al. 2022 (DNP3 IDS dataset)
source: https://zenodo.org/records/7348493
- **paired_replay** = no: attacks are unauthorized commands + DoS; DNP3 not Modbus
- **process_model** = no: network-flow dataset, not a physical-process model
- **multiple_defenses** = no: a dataset/IDS, not a multi-defense stack
- **measured_latency** = no: detection metrics reported; latency not the focus
- **adaptive_replay** = no: 9 attacks, no adaptive replay
- **learned_detector** = yes: ML IDS trained/evaluated on the labelled flows
- **public_artifacts** = yes: dataset public on Zenodo + IEEE DataPort (DOI 10.21227/s7h0-b081)

### Alsabbagh et al., CCNC 2023 (stealthy FCI)
source: doi:10.1109/CCNC51644.2023.10059804
- **paired_replay** = yes: records valid request/response pairs offline, replays stored response on each HMI request
- **process_model** = partial: Modbus SCADA testbed; physical-process modeling depth not detailed
- **multiple_defenses** = no: attack paper; no measured multi-defense evaluation
- **measured_latency** = no: no detection-latency metric
- **adaptive_replay** = partial: stealthy replay keeps operator view normal, but forging incrementing counters not stated
- **learned_detector** = no: no learned detector
- **public_artifacts** = no: not stated

### Dehlaghi-Ghadim et al., ICSSIM 2023
source: https://arxiv.org/abs/2210.13325
- **paired_replay** = no: framework ships attack scripts; paired-replay specifically not stated
- **process_model** = yes: bottle-filling process, software/hardware-in-the-loop physical simulation
- **multiple_defenses** = no: testbed-building framework, not a defense stack
- **measured_latency** = no: no detection-latency metric
- **adaptive_replay** = no: not described
- **learned_detector** = no: enables IDS research but ships no detector
- **public_artifacts** = yes: sample testbed + attack scripts released publicly

