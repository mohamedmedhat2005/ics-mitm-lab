#!/usr/bin/env bash
# Phase 2 serial chain (these all contend for the shared PLC, so run in order).
# Each step logs to its own file. A failing step does not abort the rest.
cd ~/ics-mitm-lab || exit 1
L=figdata11/_chain; mkdir -p "$L"
echo "CHAIN START $(date -Is)" | tee "$L/chain.log"
step(){ echo "=== $1 START $(date -Is) ===" | tee -a "$L/chain.log"; }
done_(){ echo "=== $1 END rc=$2 $(date -Is) ===" | tee -a "$L/chain.log"; }

step p24;         N=10 bash analysis/phase2/p2_4_interlock.sh   > "$L/p24.out" 2>&1;  done_ p24 $?

sed 's#figdata11/failopen_v3#figdata11/failopen_n30#' analysis/p20_failopen_v3.sh > analysis/phase2/_failopen_n30.sh
step failopen_n30; bash analysis/phase2/_failopen_n30.sh 30     > "$L/failopen_n30.out" 2>&1; done_ failopen_n30 $?

step p26_record;  bash analysis/phase2/p2_6_record.sh 4          > "$L/p26_record.out" 2>&1; done_ p26_record $?
step p26_eval;    python3 analysis/phase2/p2_6_eval.py           > "$L/p26_eval.out" 2>&1; done_ p26_eval $?

step p25;         bash analysis/phase2/p2_5_integrated.sh 30      > "$L/p25.out" 2>&1; done_ p25 $?

echo "CHAIN DONE $(date -Is)" | tee -a "$L/chain.log"
