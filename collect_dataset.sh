#!/usr/bin/env bash
# Generate a labelled dataset for the Layer-8 model by running collector.py
# across several normal and attack sessions.
#
# REAL testbed usage:
#   1) set PLC_HOST/PLC_PORT below to reach your PLC (use 127.0.0.1 if port-forwarded).
#   2) set ATTACK_CMD to your own attack trigger (e.g. "bash run_fdi.sh").
#   3) bash collect_dataset.sh
#
# MOCK usage (no testbed, pipeline test):  bash collect_dataset.sh mock
set -e

MODE="${1:-real}"
OUT="dataset.csv"
RATE=5
DUR=120
N_NORMAL=8
N_ATTACK=8

PLC_HOST="172.20.0.10"     # <-- your PLC ip
PLC_PORT="502"
ATTACK_CMD=""              # <-- e.g. "bash run_fdi.sh"  (leave empty if you trigger it manually)

rm -f "$OUT"

if [ "$MODE" = "mock" ]; then
  for i in $(seq 1 "$N_NORMAL"); do
    python3 collector.py --mock --label 0 --session "normal_$i" --duration "$DUR" --rate "$RATE" --out "$OUT"
  done
  for i in $(seq 1 "$N_ATTACK"); do
    TYPE=$([ $((i % 2)) -eq 0 ] && echo adaptive || echo naive)
    python3 collector.py --mock --attack-type "$TYPE" --label 1 --session "attack_${TYPE}_$i" \
      --duration "$DUR" --rate "$RATE" --out "$OUT" --attack-start 20 --attack-end $((DUR - 10))
  done
else
  # --- normal sessions ---
  for i in $(seq 1 "$N_NORMAL"); do
    python3 collector.py --host "$PLC_HOST" --port "$PLC_PORT" --label 0 \
      --session "normal_$i" --duration "$DUR" --rate "$RATE" --out "$OUT"
  done
  # --- attack sessions ---
  for i in $(seq 1 "$N_ATTACK"); do
    if [ -n "$ATTACK_CMD" ]; then
      ( sleep 20; eval "$ATTACK_CMD" ) &   # fire the attack 20 s into the session
      ATK_PID=$!
    fi
    python3 collector.py --host "$PLC_HOST" --port "$PLC_PORT" --label 1 \
      --session "attack_$i" --duration "$DUR" --rate "$RATE" --out "$OUT" \
      --attack-start 20 --attack-end $((DUR - 10))
    [ -n "$ATTACK_CMD" ] && wait "$ATK_PID" 2>/dev/null || true
  done
fi

echo "done -> $OUT"
python3 - "$OUT" <<'PY'
import csv, sys
from collections import Counter
rows = list(csv.DictReader(open(sys.argv[1])))
print("rows:", len(rows), "| labels:", dict(Counter(r["label"] for r in rows)),
      "| sessions:", len(set(r["session"] for r in rows)))
PY
