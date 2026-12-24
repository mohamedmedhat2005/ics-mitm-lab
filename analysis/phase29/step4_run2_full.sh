#!/usr/bin/env bash
# STEP 4 run2 full campaign driver (2026-12-24). The fixed step4_conditions.sh (netns-safe
# bring-up, level-only interlock arm L, per-trial single-interlock + reg9-advancing assert,
# per-block positive control, corrected smoke) already passed its smoke this session, so this
# driver runs the pre-registered interleave directly WITHOUT a third redundant smoke.
#   A, B, C interleaved in cumulative-cap tiers for balance + resumability (do_one skips done
#   pred_<tag>.json): 10/20/30 attack, 4/7/10 benign per condition. Stops on an invalid-run
#   guard (rc 7). DEADLINE unset (daytime run, no 02:40 cutoff). No push, no paper edits.
set -u
cd ~/ics-mitm-lab || exit 1
S=analysis/phase29/step4_conditions.sh
log(){ echo "[$(date '+%m-%d %H:%M:%S')] RUN2 $*"; }
na_caps="10 20 30"; nb_caps="4 7 10"; i=0
for na in $na_caps; do
  i=$((i+1)); nb=$(echo "$nb_caps" | cut -d' ' -f"$i")
  for cond in A B C; do
    log "tier na=$na nb=$nb cond=$cond"
    bash "$S" run "$cond" "$na" "$nb" 45
    rc=$?
    [ "$rc" = 7 ] && { log "cond $cond hit an invalid-run guard (see figdata14/step4/STATUS.md); stopping STEP 4 run2"; exit 7; }
    [ "$rc" != 0 ] && log "cond $cond (na=$na nb=$nb) returned rc=$rc"
  done
done
log "=== STEP 4 run2 full campaign done ==="
