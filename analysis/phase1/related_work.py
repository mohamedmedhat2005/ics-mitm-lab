#!/usr/bin/env python3
"""
Phase 1.5 - Related-work comparison table.

Columns (capability): paired-replay attack, process-level model, multiple
defenses, measured latency, adaptive replay, learned detector, public artifacts.

Rule: a cell is "yes" only if the paper CLEARLY states/demonstrates it;
otherwise "no" or "partial". Evidence for every cell is recorded. Evidence here
comes from each paper's public abstract / record (URLs in SOURCES); the authors
should re-verify each cell against the exact cited PDF before submission.

NOTE: b_sbseg (Matos et al., WTICG-SBSeg 2026) confirmed from the SBC proceedings
record (DOI 10.5753/sbseg_estendido.2026.29307). It is the closest related work:
same domain (water/effluent treatment), Modbus TCP, Docker, MitM/FDI, ARP defense.

Outputs: analysis/phase1/related_work.csv , related_work.md
"""
import csv, os

HERE = os.path.dirname(os.path.abspath(__file__))

COLS = ["paired_replay", "process_model", "multiple_defenses",
        "measured_latency", "adaptive_replay", "learned_detector", "public_artifacts"]

SOURCES = {
    "This work (ics-mitm-lab)": "this repository",
    "Khalifa, ETASR 2026": "https://www.etasr.com/index.php/ETASR/article/view/16126",
    "Matos et al., WTICG-SBSeg 2026": "https://sol.sbc.org.br/index.php/sbseg_estendido/article/view/44499 (DOI 10.5753/sbseg_estendido.2026.29307)",
    "Radoglou-Grammatikis et al. 2022 (DNP3 IDS dataset)": "https://zenodo.org/records/7348493",
    "Alsabbagh et al., CCNC 2023 (stealthy FCI)": "doi:10.1109/CCNC51644.2023.10059804",
    "Dehlaghi-Ghadim et al., ICSSIM 2023": "https://arxiv.org/abs/2210.13325",
}

# each cell: (mark, evidence)
T = {
    "This work (ics-mitm-lab)": {
        "paired_replay":     ("yes", "paired request/response replay, fdi_adaptive.py"),
        "process_model":     ("yes", "tank ODE in plc_server.py; equations analysis/phase1 (1.1)"),
        "multiple_defenses": ("yes", "6 defenses measured in isolation: liveness, interlock, DPI, mTLS, anti-ARP, ML"),
        "measured_latency":  ("yes", "liveness 4.03s, interlock 0.27s, anti-ARP 1.78s, with 95% CIs (1.2)"),
        "adaptive_replay":   ("yes", "forged incrementing heartbeat (ADAPTIVE mode); evades liveness 0/30"),
        "learned_detector":  ("yes", "RF/LR Layer 8, recording-level LORO F1=0.984 (1.3)"),
        "public_artifacts":  ("partial", "full repo + raw per-trial logs present; public release not yet confirmed"),
    },
    "Khalifa, ETASR 2026": {
        "paired_replay":     ("no", "attack phases are recon/actuator-manip/monitoring/setpoint-tamper, not replay"),
        "process_model":     ("partial", "ModBus_SIM simulated environment; process-model depth not detailed in abstract"),
        "multiple_defenses": ("partial", "defense-in-depth MITIGATION (e.g. segmentation), design-level not measured detection"),
        "measured_latency":  ("no", "reports 100% attack success; no detection-latency metric in record"),
        "adaptive_replay":   ("no", "not described"),
        "learned_detector":  ("no", "no learned detector in the record"),
        "public_artifacts":  ("no", "not stated in record"),
    },
    "Matos et al., WTICG-SBSeg 2026": {
        "paired_replay":     ("no", "MitM actuator manipulation + FDI into level registers (operator sees a value differing from the real state); paired request/response replay not described"),
        "process_model":     ("yes", "Python digital twin of an effluent-treatment plant (OpenPLC + FUXA SCADA, Docker, Modbus TCP)"),
        "multiple_defenses": ("no", "single defense: active link-layer bidirectional Gratuitous ARP"),
        "measured_latency":  ("no", "no detection-latency metric in the record"),
        "adaptive_replay":   ("no", "not described"),
        "learned_detector":  ("no", "link-layer ARP defense, no learned detector"),
        "public_artifacts":  ("yes", "titled an open-source cyber range, built from OpenPLC + FUXA + Python twin"),
    },
    "Radoglou-Grammatikis et al. 2022 (DNP3 IDS dataset)": {
        "paired_replay":     ("no", "attacks are unauthorized commands + DoS; DNP3 not Modbus"),
        "process_model":     ("no", "network-flow dataset, not a physical-process model"),
        "multiple_defenses": ("no", "a dataset/IDS, not a multi-defense stack"),
        "measured_latency":  ("no", "detection metrics reported; latency not the focus"),
        "adaptive_replay":   ("no", "9 attacks, no adaptive replay"),
        "learned_detector":  ("yes", "ML IDS trained/evaluated on the labelled flows"),
        "public_artifacts":  ("yes", "dataset public on Zenodo + IEEE DataPort (DOI 10.21227/s7h0-b081)"),
    },
    "Alsabbagh et al., CCNC 2023 (stealthy FCI)": {
        "paired_replay":     ("yes", "records valid request/response pairs offline, replays stored response on each HMI request"),
        "process_model":     ("partial", "Modbus SCADA testbed; physical-process modeling depth not detailed"),
        "multiple_defenses": ("no", "attack paper; no measured multi-defense evaluation"),
        "measured_latency":  ("no", "no detection-latency metric"),
        "adaptive_replay":   ("partial", "stealthy replay keeps operator view normal, but forging incrementing counters not stated"),
        "learned_detector":  ("no", "no learned detector"),
        "public_artifacts":  ("no", "not stated"),
    },
    "Dehlaghi-Ghadim et al., ICSSIM 2023": {
        "paired_replay":     ("no", "framework ships attack scripts; paired-replay specifically not stated"),
        "process_model":     ("yes", "bottle-filling process, software/hardware-in-the-loop physical simulation"),
        "multiple_defenses": ("no", "testbed-building framework, not a defense stack"),
        "measured_latency":  ("no", "no detection-latency metric"),
        "adaptive_replay":   ("no", "not described"),
        "learned_detector":  ("no", "enables IDS research but ships no detector"),
        "public_artifacts":  ("yes", "sample testbed + attack scripts released publicly"),
    },
}


def main():
    papers = list(T.keys())
    with open(os.path.join(HERE, "related_work.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["paper"] + COLS + ["source"])
        for p in papers:
            w.writerow([p] + [T[p][c][0] for c in COLS] + [SOURCES[p]])

    with open(os.path.join(HERE, "related_work.md"), "w") as f:
        f.write("# Phase 1.5 - Related-work comparison\n\n")
        f.write("A cell is `yes` only where the paper clearly states/demonstrates it. "
                "Evidence from public records; re-verify against the exact cited PDFs.\n\n")
        hdr = ["paper"] + COLS
        f.write("| " + " | ".join(hdr) + " |\n|" + "---|" * len(hdr) + "\n")
        for p in papers:
            f.write("| " + p + " | " + " | ".join(T[p][c][0] for c in COLS) + " |\n")
        f.write("\n## Evidence per cell\n\n")
        for p in papers:
            f.write(f"### {p}\nsource: {SOURCES[p]}\n")
            for c in COLS:
                mk, ev = T[p][c]
                f.write(f"- **{c}** = {mk}: {ev}\n")
            f.write("\n")
    print("wrote: related_work.csv, related_work.md")
    print("\t".join(["paper"[:26]] + [c[:9] for c in COLS]))
    for p in papers:
        print(p[:26].ljust(26) + "\t" + "\t".join(T[p][c][0][:9] for c in COLS))


if __name__ == "__main__":
    main()
