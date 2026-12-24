#!/usr/bin/env python3
# STEP 3 rise-rate analysis (PREREG item: check whether competing pump writes slowed the climb).
# For each VALID trial, from the 10 Hz trace and the stall JSON, measure:
#   - pre_rate : least-squares rise rate (cm/s) of the level during the attack BEFORE the stall
#                (onset_s -> stop_elapsed_s), with pump duty in that window
#   - post_rate: least-squares rise rate (cm/s) AFTER the stall, from the stall to the peak,
#                with pump duty in that window (duty < 1 == the operator's pump=0 writes competed)
# The nominal PLC pump rate is 2 cm/s (PUMP_RATE_CM). If the measured effective rate is below
# 2 cm/s, the stall test does NOT exercise the worst case and the peak understates it.
import csv, json, glob, statistics as st, sys

NOMINAL = 2.0  # PUMP_RATE_CM, cm per 1 s tick

def slope(ts, ys):
    n = len(ts)
    if n < 2:
        return None
    mt = sum(ts) / n; my = sum(ys) / n
    den = sum((t - mt) ** 2 for t in ts)
    if den == 0:
        return None
    return sum((ts[i] - mt) * (ys[i] - my) for i in range(n)) / den

def duty(win):
    return (sum(1 for r in win if r['pump'] == 1) / len(win)) if win else None

def analyze(arm):
    out = []
    for jf in sorted(glob.glob(f'figdata14/step3/arm_{arm}/stall_*.json'),
                     key=lambda p: int(p.split('stall_')[1].split('.json')[0])):
        t = int(jf.split('stall_')[1].split('.json')[0])
        d = json.load(open(jf))
        tr = f'figdata14/step3/arm_{arm}/trace_{t}.csv'
        trace = []
        for r in csv.DictReader(open(tr)):
            trace.append({'t': float(r['t_rel']), 'lvl': int(r['level']), 'pump': int(r['pump'])})
        onset = float(d['onset_s']); tstop = float(d['stop_elapsed_s'])
        Lstop = int(d['level_at_stop']); peak = int(d['peak_level'])
        pre = [r for r in trace if onset <= r['t'] <= tstop]
        after = [r for r in trace if r['t'] >= tstop]
        # time the level first reaches the trial's peak at/after the stall
        tpeak = next((r['t'] for r in after if r['lvl'] >= peak), after[-1]['t'] if after else tstop)
        climb = [r for r in trace if tstop <= r['t'] <= tpeak]
        pre_rate = slope([r['t'] for r in pre], [r['lvl'] for r in pre]) if len(pre) >= 2 else None
        post_rate = slope([r['t'] for r in climb], [r['lvl'] for r in climb]) if len(climb) >= 2 else None
        out.append(dict(trial=t, Lstop=Lstop, peak=peak, rise_cm=peak - Lstop,
                        rise_time=round(tpeak - tstop, 3),
                        pre_rate=pre_rate, pre_duty=duty(pre),
                        post_rate=post_rate, post_duty=duty(climb)))
    return out

def med(xs):
    xs = [x for x in xs if x is not None]
    return st.median(xs) if xs else None

if __name__ == '__main__':
    outcsv = sys.argv[1] if len(sys.argv) > 1 else None
    allrows = []
    for arm in ('OFF', 'ON'):
        rows = analyze(arm)
        for r in rows:
            r['arm'] = arm
        allrows += rows
        pre = [r['pre_rate'] for r in rows]
        post = [r['post_rate'] for r in rows]
        pdu = [r['pre_duty'] for r in rows]
        cdu = [r['post_duty'] for r in rows]
        print(f"=== arm {arm}: n={len(rows)} valid trials ===")
        print(f"  pre-stall  rise rate (cm/s): median {med(pre):.2f}  min {min(x for x in pre if x is not None):.2f}  max {max(x for x in pre if x is not None):.2f}   (nominal {NOMINAL})")
        print(f"  pre-stall  pump duty        : median {med(pdu):.2f}")
        pr = med(post)
        if pr is not None:
            print(f"  post-stall rise rate (cm/s): median {pr:.2f}  min {min(x for x in post if x is not None):.2f}  max {max(x for x in post if x is not None):.2f}")
        print(f"  post-stall pump duty        : median {med(cdu):.2f}")
        print(f"  peak (cm)                   : median {med([r['peak'] for r in rows])}  min {min(r['peak'] for r in rows)}  max {max(r['peak'] for r in rows)}")
        print()
    if outcsv:
        with open(outcsv, 'w', newline='') as f:
            w = csv.DictWriter(f, fieldnames=['arm', 'trial', 'Lstop', 'peak', 'rise_cm',
                                              'rise_time', 'pre_rate', 'pre_duty', 'post_rate', 'post_duty'])
            w.writeheader()
            for r in allrows:
                w.writerow(r)
        print(f"per-trial rows -> {outcsv}")
