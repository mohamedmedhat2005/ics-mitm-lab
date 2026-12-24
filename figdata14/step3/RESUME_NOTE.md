# STEP 3 (level-matched fail-safe) -- pause and resume log

## Pause at 20 + 20 valid trials (2026-12-24 02:42 EET)
The fixed, level-matched STEP 3 campaign (PID 717192) was paused at **20 valid trials per
arm** because it reached the pre-registered overnight time limit (no new trial after 02:40
Cairo). It was NOT stopped by any invalid-run guard (no figdata14/step3/STATUS.md was written)
and NOT stopped because of its results. At the pause, both arms were fully level-matched
(stall median 89 cm) with 0 invalid trials logged. Source: figdata14/step3_rerun.log,
figdata14/step3/arm_{OFF,ON}/metrics.csv.

## Resume to 30 + 30 valid (2026-12-24, daytime)
Resumed with the SAME frozen per-trial runner (analysis/phase29/step3_failsafe.sh), the SAME
OFF/ON interleave order in blocks of 5, and the SAME validity rules (start 78 +/- 2 cm; stall
in [88,90] cm with pump==1, watchdog state 'T', reg9 frozen, safety==0; both hmi and attacker
containers up at end of trial; never overflow). The overnight 02:40 deadline no longer applies
(DEADLINE unset). The invalid-run guards are unchanged (3 invalid in a row, or >5 in one arm,
stop the campaign and write figdata14/step3/STATUS.md). Trials 1-20 per arm are reused as-is
(each already wrote stall_<t>.json); the resume adds trials 21-30 per arm.
Runner: analysis/phase29/step3_resume.sh. Log: figdata14/step3_resume.log.
