#!/usr/bin/env python3
"""STEP 4 XGBoost alarm timing vs attack onset (onset-aware detection count).

The per-trial summary_<tag>.json floors the XGBoost alarm time at the onset (8 s) and reports a
detection latency of 0 s for any alarm that was already active before the onset. That counts a
pre-attack false alarm as an onset detection. This script reads the raw ticks_<tag>.csv traces
instead and splits the XGBoost alarms of the STEP 4 attack trials into:

  - a genuine post-onset detection : the first alarm_xgb == 1 occurs at op_t_rel >= 8 s
  - a pre-onset false alarm         : the first alarm_xgb == 1 occurs before 8 s (false at onset)

It writes figdata14/step4/xgb_alarm_onset.csv (one row per alarming attack trial) and returns the
per-condition counts for the STEP 5 report. No new trials; recorded telemetry only.
"""
import csv, glob, os

ONSET = 8.0
CONDS = ("A", "B", "C")
STEP4 = "figdata14/step4"


def _first_xgb_alarm(path):
    """Return op_t_rel of the first alarm_xgb==1 row, or None."""
    for r in csv.DictReader(open(path)):
        try:
            if int(float(r["alarm_xgb"])) == 1:
                return float(r["op_t_rel"])
        except (KeyError, ValueError):
            continue
    return None


def counts():
    """Per-condition onset-aware XGBoost counts over the attack trials."""
    out = {}
    for c in CONDS:
        detect, false_pre = [], []
        for f in sorted(glob.glob(f"{STEP4}/{c}/ticks_{c}_atk_*.csv")):
            tag = os.path.basename(f)[len("ticks_"):-len(".csv")]
            t = _first_xgb_alarm(f)
            if t is None:
                continue
            (detect if t >= ONSET else false_pre).append((tag, round(t, 3)))
        out[c] = {"detect": detect, "false_pre": false_pre,
                  "n_detect": len(detect), "n_false_pre": len(false_pre)}
    return out


def write_csv(dest=f"{STEP4}/xgb_alarm_onset.csv"):
    c = counts()
    with open(dest, "w", newline="") as fh:
        wr = csv.writer(fh)
        wr.writerow(["cond", "tag", "first_alarm_op_t_rel_s", "classification"])
        for cond in CONDS:
            for tag, t in c[cond]["detect"]:
                wr.writerow([cond, tag, t, "post_onset_detection"])
            for tag, t in c[cond]["false_pre"]:
                wr.writerow([cond, tag, t, "pre_onset_false_alarm"])
    return dest


def main():
    """Markdown block for embedding / standalone audit."""
    c = counts()
    L = ["### STEP 4 — XGBoost alarm timing vs onset (onset-aware)",
         "Source: `figdata14/step4/<cond>/ticks_<tag>.csv` (`alarm_xgb`, `op_t_rel`); onset = 8 s. "
         "The summary_<tag>.json detection-latency field floors pre-onset alarms to the onset, so it "
         "over-counts; this table uses the true first-alarm time. Raw rows: "
         "`figdata14/step4/xgb_alarm_onset.csv`.", "",
         "| cond | post-onset detections (genuine) | pre-onset false alarms (false at onset) |",
         "|---|---|---|"]
    for cond in CONDS:
        d = ", ".join(f"{t} @ {s:.0f}s" for t, s in c[cond]["detect"]) or "—"
        fp = ", ".join(f"{t} @ {s:.0f}s" for t, s in c[cond]["false_pre"]) or "—"
        L.append(f"| {cond} | {c[cond]['n_detect']} ({d}) | {c[cond]['n_false_pre']} ({fp}) |")
    L.append("")
    return "\n".join(L)


if __name__ == "__main__":
    p = write_csv()
    md = main()
    open(f"{STEP4}/XGB_ONSET.md", "w").write(md + "\n")
    print(md)
    print(f"\n--- wrote {p} and {STEP4}/XGB_ONSET.md ---")
