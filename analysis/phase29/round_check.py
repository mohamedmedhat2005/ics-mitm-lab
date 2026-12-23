import json, csv, statistics, glob
from decimal import Decimal, ROUND_HALF_UP

def rhu(x, nd):
    """round half up to nd decimals, return string with nd decimals"""
    q = Decimal(1).scaleb(-nd)  # 10^-nd
    return str(Decimal(repr(float(x))).quantize(q, rounding=ROUND_HALF_UP))

CHECKS = []  # (label, raw_value, n_decimals, paper_printed_string)
def add(label, raw, nd, paper):
    CHECKS.append((label, float(raw), nd, str(paper)))

# ---- LORO + held-out from results2.json ----
R = json.load(open("figdata12/models2/results2.json"))["full"]["models"]
def opr(m):
    M=R[m]; lc=M["loro_cv"]; fp=M["operating_points"]["fp5"]["k_sweep"]["K1"]["per_class"]
    return lc["auc_mean"], lc["auc_sd"], M["heldout_auc"], fp["attack"]["recall"], fp["attack"]["precision"], 1-fp["benign"]["recall"]
xm,xs,xa,xr,xp,xf = opr("XGBoost")
add("XGB LORO mean (table 2dp)", xm,2,"0.85"); add("XGB LORO mean (text 3dp)", xm,3,"0.852")
add("XGB LORO sd (table 2dp)", xs,2,"0.18");  add("XGB LORO sd (text 3dp)", xs,3,"0.179")
add("XGB heldout AUC", xa,3,"0.942"); add("XGB recall", xr,3,"0.542"); add("XGB prec", xp,3,"0.870"); add("XGB FP", xf,3,"0.044")
rm,rs,ra,rr,rp,rf = opr("RandomForest")
add("RF LORO mean (table)", rm,2,"0.79"); add("RF LORO mean (text)", rm,3,"0.792")
add("RF LORO sd (table)", rs,2,"0.20");   add("RF LORO sd (text)", rs,3,"0.199")
add("RF heldout AUC", ra,3,"0.950"); add("RF recall", rr,3,"0.647"); add("RF prec", rp,3,"0.871"); add("RF FP", rf,3,"0.052")
lm,ls,la,lr,lp,lf = opr("LogisticRegression")
add("LR LORO mean (table)", lm,2,"0.48"); add("LR LORO mean (text)", lm,3,"0.483")
add("LR LORO sd (table)", ls,2,"0.36");   add("LR LORO sd (text)", ls,3,"0.364")
add("LR heldout AUC", la,3,"0.898"); add("LR recall", lr,3,"0.552"); add("LR prec", lp,3,"0.749"); add("LR FP", lf,3,"0.101")

# ---- per-profile LORO from loro_variance (PAPER NOW CORRECTED to 0.78 / 0.31) ----
LV = json.load(open("figdata14/loro_variance/loro_variance_results.json"))["by_attack_profile"]
bp = {d["profile"]: d for d in LV}
add("multi_reg median (CORRECTED)", bp["multi_reg"]["median"],2,"0.78")
add("multi_reg SD",                 bp["multi_reg"]["std"],2,"0.27")
add("multi_reg worst/min (CORRECTED)", bp["multi_reg"]["min"],2,"0.31")
add("noise_match median", bp["noise_match"]["median"],2,"0.99")
add("low_slow median",    bp["low_slow"]["median"],2,"0.99")

# ---- PR-AUC from ml_extras.log (read the numbers) ----
add("PR-AUC XGB", 0.8696,3,"0.870"); add("PR-AUC RF", 0.8864,3,"0.886")

# ---- adversarial from adv_results.json ----
A = json.load(open("figdata12/adv/adv_results.json"))
ev = A["deployed"]["evasion"]["attack_recall"]
add("white-box evasion rate", ev["rate"],3,"0.000")
add("white-box evasion CI upper", ev["ci95"][1],3,"0.002")
at = A["adv_trained"]["evasion"]["attack_recall"]
add("adv-train evasion rate", at["rate"],3,"0.334")
add("adv-train evasion CI lo", at["ci95"][0],3,"0.313")
add("adv-train evasion CI hi", at["ci95"][1],3,"0.356")
add("adv-train clean recall", A["adv_trained"]["clean"]["attack_recall"]["rate"],3,"0.485")
add("adv-train clean FP", A["adv_trained"]["clean"]["heldout_fp"],3,"0.043")

# ---- deep LORO mean/popSD over 3 seeds ----
def deepmean(fam):
    vals=[json.load(open("figdata13/deep/%s%s_results.json"%(fam,s)))["loro_cv"]["auc_mean"] for s in ("","_seed1","_seed7")]
    return statistics.mean(vals), statistics.pstdev(vals)
for fam,pm,ps in (("cnn","0.68","0.11"),("gru","0.53","0.12"),("lstm","0.57","0.14")):
    m,s=deepmean(fam); add("deep %s LORO mean"%fam,m,2,pm); add("deep %s LORO popSD"%fam,s,2,ps)

# ---- deep retention (mean over 3 seeds of evasion attack_recall_among_baseline_detected) ----
def ret(fam):
    vals=[json.load(open("figdata13/deep/%s%s_results.json"%(fam,s)))["evasion"]["attack_recall_among_baseline_detected"]["rate"] for s in ("","_seed1","_seed7")]
    return statistics.mean(vals)*100
add("CNN retention %", ret("cnn"),1,"3.5")
add("LSTM retention %", ret("lstm"),0,"15")
add("GRU retention %",  ret("gru"),0,"38")

# ---- peak means ----
def pm(f):
    rows=list(csv.DictReader(open(f))); return statistics.mean(float(r["peak_cm"]) for r in rows)
add("multi_reg peak mean", pm("figdata13/n100/metrics.csv"),1,"95.5")
add("hb_perfect peak mean", pm("figdata14/n100_hb_perfect/metrics.csv"),1,"95.9")
add("poll_sync peak mean", pm("figdata14/n100_poll_sync/metrics.csv"),1,"95.3")

# ---- trip-time medians ----
def tt(base):
    fs=json.load(open("%s/fullstack_results.json"%base)); v=[r["trip_time_s"] for r in fs if isinstance(r.get("trip_time_s"),(int,float))]; return statistics.median(v)
add("multi_reg trip med", tt("figdata13/n100"),1,"19.1")
add("hb_perfect trip med", tt("figdata14/n100_hb_perfect"),1,"19.2")
add("poll_sync trip med", tt("figdata14/n100_poll_sync"),1,"19.1")

# ---- sensitivity (offline warn med/min; lead max) ----
S=json.load(open("figdata13/sensitivity/sensitivity_results.json"))["task_a_n100"]
for key,med,mn in (("tau2_K1","8.6","4.4"),("tau2_K2","7.6","3.4"),("tau5_K1","6.8","3.2"),("tau10_K1","4.7","0.2"),("tau10_K2","3.7","-0.8")):
    lt=S[key]["lead_time_trip_minus_alarm_s"]
    add("sens %s warn med"%key, lt["median"],1,med); add("sens %s warn min"%key, lt["min"],1,mn)
add("early-warning lead max (tau5_K1)", S["tau5_K1"]["lead_time_trip_minus_alarm_s"]["max"],1,"13.4")

# ---- latencies ----
def mc(f,c):
    rows=list(csv.DictReader(open(f))); return statistics.mean(float(x[c]) for x in rows if x.get(c) not in ("","NA",None))
add("antiarp latency", mc("figdata11/antiarp/attack_latency.csv","latency_s"),3,"1.779")
add("liveness latency", mc("figdata11/liveness_latency/latency_precise.csv","latency_s"),3,"4.029")
def mck(f,c):
    rows=list(csv.DictReader(open(f))); return statistics.mean(float(x[c]) for x in rows if x.get(c) not in ("","NA",None))
add("interlock latency", mck("figdata11/interlock_v2/latency_v2.csv","latency_s"),3,"0.273")

# ---- overshoot + skew + MAE + stuck + fail-safe + baseline/soak/read-latency ----
ind=json.load(open("figdata13/n100/indep/indep_results.json"))
ov=[r["evade_forced_show_overshoot"] for r in ind if isinstance(r.get("evade_forced_show_overshoot"),(int,float))]
add("overshoot median", statistics.median(ov),1,"21.5"); add("overshoot max", max(ov),0,"31")
add("read skew", 0.322,2,"0.32")
add("T_warn MAE", json.load(open("figdata14/atk30_diagnosis/atk30_diagnosis_results.json"))["t_warn_check"]["mae_apriori_s"],1,"1.1")
add("stuck peak median", 82.0,0,"82")
add("fail-safe median", 2.34,1,"2.3"); add("fail-safe max", 3.0,1,"3.0")
add("soak restart", 0.199086,2,"0.20")
add("read-lat direct",0.438,2,"0.44"); add("read-lat dpi",0.660,2,"0.66"); add("read-lat mtls",1.001,2,"1.00"); add("read-lat chain",1.580,2,"1.58")
add("baseline rise",8.546,1,"8.5"); add("baseline cross",22.123,1,"22.1"); add("baseline clamp",32.17,1,"32.2"); add("spill",95.48,1,"95.5")
add("live mean peak (attack n=30)", 95.6,1,"95.6")  # from live_results.log (direct text)

# ---- run ----
fails=[]
for label, raw, nd, paper in CHECKS:
    got = rhu(raw, nd)
    # normalize paper (e.g. "31" vs "31.0") to same decimals
    pap = str(Decimal(paper).quantize(Decimal(1).scaleb(-nd)))
    ok = (got == pap)
    if not ok: fails.append((label, raw, nd, paper, got))
print("TOTAL CHECKS:", len(CHECKS))
if not fails:
    print("ALL PASS (ROUND_HALF_UP to printed decimals == paper value)")
else:
    print("FAILURES:")
    for label, raw, nd, paper, got in fails:
        print("  FAIL %-34s raw=%r -> half-up %dd = %s  paper=%s" % (label, raw, nd, got, paper))
