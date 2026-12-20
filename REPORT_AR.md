# تقرير Phase 2.0 — إعادة قياس النتايج غير المتتبّعة

**المشروع:** ics-mitm-lab (ورقة IPCS-2027 + تقرير CCY4301)
**التاريخ:** 2026-12-18
**القاعدة:** كل رقم جديد طالع من script اتشغّل في الجلسة دي، وكل الـ raw logs اتحفظت تحت `figdata11/`.
لو القيمة القديمة في `CLAUDE_HANDOFF.md` مش متتبّعة لملف، مكتوب "غير متتبّعة". مفيش أي ملف قديم اتغيّر.

المصطلحات بالـ English مع شرح أول مرة: **latency** (زمن الاستجابة)، **false alarm** (إنذار كاذب)،
**soak** (تشغيل مطوّل للتأكد من الاستقرار)، **fail-open** (الدفاع بيفشل لوضع غير آمن)،
**fail-closed** (بيفشل لوضع آمن = بيطلّع إنذار)، **netem** (محاكاة تشويش الشبكة)،
**drop-all** (إسقاط كل الردود).

---

## 1) جدول الملخّص (القيمة القديمة / الجديدة / n / الملف المصدر)

| البند | القديمة (handoff) | الجديدة المقيسة | n | الملف المصدر |
|---|---|---|---|---|
| Liveness alarm latency (static replay) | 4.005 ± 0.002 s (غير متتبّعة) | **4.029 ± 0.012 s**، كشف 30/30 | 30 | `figdata11/liveness_latency/latency_precise.csv` |
| Interlock detect→command latency | ~0.50 s (غير متتبّعة) | **0.273 ± 0.154 s** (من PLC log، نفس الساعة) | 29 | `figdata11/interlock_v2/latency_v2.csv` |
| Interlock trips (adaptive) | 30/30 | **29/30** (trial واحد الهجوم مـا اتسلّمش) | 30 | `figdata11/interlock_v2/latency_v2.csv` |
| Interlock benign false trips | 0/300 (غير متتبّعة) | **0/340 polls** | 340 poll | `figdata11/interlock/soak_watchdog.log`, `soak_meta.txt` |
| DPI benign soak (authorized writes) | 0/50 (غير متتبّعة) | **60/60 REACHED**، 0 false block | 60 | `figdata11/dpi_soak/dpi_soak.csv` |
| Anti-ARP detection rate | 20/20 (غير متتبّعة) | **30/30** | 30 | `figdata11/antiarp/attack_latency.csv` |
| Anti-ARP detection latency | 0.82 ± 0.04 s (غير متتبّعة) | **1.779 ± 0.014 s** | 30 | `figdata11/antiarp/attack_latency.csv` |
| Anti-ARP benign false alarms | 0/40 | **0/40** | 40 | `figdata11/antiarp/benign.csv` |
| Liveness restart window (false alarm) | "restart DOES trigger" (نص يناقض أرقامه) | **0/3 نوافذ اتألمت** (الوضع القديم) | 3 | `figdata11/liveness_restart/restart.txt` |
| Tank: rise / 100cm / clamp / spill | 8.5 / 22.1 / 32.2 s / 95.5 cm·s | **8.5 / 22.1 / 32.2 s / 95.48 cm·s** (مطابقة) | — | `figdata11/tank_recompute/tank_metrics.txt` |
| ML (seed 42) split / F1 | 24/12 seg، 761/375، 156/219؛ RF 0.998 / LR 0.975 | **مطابقة بالظبط** | 12 recordings | `figdata11/ml_rerun_seed42/run.log` |

---

## 2) نتيجة أمانة: الحملة المدمجة (integrated) القديمة مـا اتشغّلتش تحت netem

- `run_integrated.sh` بيطبّق `tc`/netem **جوّه حاوية hmi**، بس image الـ hmi **مفهوش `tc`** (اتأكد: `command -v tc` → غير موجود).
- الشرط بيفشل، والرسالة "netem not applied ... running without injected impairment" بترجع لكن النداء بيرميها في `/dev/null`، فمفيش أثر اتسجّل.
- `figdata8/` فيه **بس** `integrated.csv`، مفيش أي سطر netem ولا `tc qdisc show` ولا حقل impairment في الـ header.
- **الخلاصة:** ادّعاء الـ handoff "integrated under netem 30±10 ms / 2% loss per log header" **مش مدعوم بأي دليل**. النتايج المدمجة (naive 30/30، adaptive 0/30 liveness + 29/30 interlock) اتقاست **من غير** تشويش شبكة. (لازم يتصحّح في الورقة.)

**إصلاح الـ netem للـ runs الجديدة** (تم):
- اتضاف `cap_add: NET_ADMIN` لخدمة `ids` في `docker-compose.yml` (ids بيشارك network namespace بتاع plc وفيه `tc`).
- اتأكد الـ netem اتطبّق فعلاً دلوقتي: `tc qdisc show` بيأكّد `netem delay 30ms 10ms loss 2%`، والـ **RTT** قفز من **0.53 ms → 32.39 ms**.
- نافذة الـ liveness تحت netem (PLC حيّ): **61 polls، 0 false alarms، الـ heartbeat اتقدّم** (netem لوحده مش بيسبّب إنذار كاذب).
- المصدر: `figdata11/netem_window/netem_window.txt` (+ `tc_show.txt`، `rtt_off.txt`، `rtt_on.txt`).

---

## 3) نتيجة أمانة: ضعف fail-open في الـ liveness monitor + الإصلاح (before/after)

**الضعف:** في `liveness_monitor.py` الأصلي، فحص الـ stall كان **جوّه بلوك القراءة الناجحة** (`if not res.isError()`).
يعني لو attacker بيـ drop كل الردود (أو الـ PLC واقع)، القراءة بتفشل والفحص بيتخطّى → **مفيش إنذار** (fail-open).
ده بيتأكّد من نافذة الـ restart (الوضع القديم): 0/3 اتألمت رغم انقطاع القراءة.

**الإصلاح** (`liveness_monitor.py`, مُفعّل بـ `LIVENESS_FIX=1`، الوضع القديم محفوظ عند `=0`):
freshness **thread مستقل** بيطلّع إنذار FAIL-CLOSED لو عدّى `tau_h`=4s من غير أي poll ناجح بـ heartbeat متقدّم،
القراءات الفاشلة ضمنها. الـ thread مستقل عن لوب القراءة عشان يشتغل حتى لو القراءة متعلّقة (blocking).

**القياس (drop-all = netem loss 100% على كارت الـ PLC، n=5 لكل وضع):**

| الوضع | إنذار خلال الـ outage | متوسط أول إنذار |
|---|---|---|
| ORIGINAL (`FIX=0`) | **0/5** (fail-open — بيفوّت الهجوم) | — |
| FIX (`FIX=1`) | **5/5** (fail-closed) | **4.37 s** |

المصدر: `figdata11/failopen_v3/summary.txt` + `summary.csv` + per-trial logs `fix{0,1}_DROP_*.log`.

**ملاحظات منهجية مهمة اتكتشفت أثناء القياس (كلها حقيقية):**
1. محاكاة الـ drop-all بـ `docker compose pause plc` **غلط**: القراءة بتتعلّق (blocks) بدل ما تعمل timeout، فمـا بتمرّنش المونيتور. الصح `netem loss 100%` على مستوى الشبكة.
2. حاوية hmi نفسها **بتموت** تحت drop كامل للردود، لإن الـ PID 1 بتاعها هو `hmi_client.py` اللي مابيعالجش الأخطاء — بتاخد المونيتور معاها. عشان كده قياس الـ before/after اتعمل والمونيتور في حاوية **بتعيش** (attacker). ده بذاته observation: محطة المشغّل بتقع تحت انقطاع كامل.
3. الـ `tc qdisc show` اتأكّد قبل كل قياس إن الـ netem اتطبّق فعلاً.

---

## 4) سبب الـ 2 misses في الـ interlock (مش warm-up)

من اللوجات: الـ watchdog مـا tripش في تلك الـ trials **لإن المستوى الحقيقي مـا وصلش 95 سم أصلاً** —
الهجوم (adaptive) مـا اتسلّمش في الوقت المناسب (الـ ARP convergence + LEARN) فالتحكّم العادي فضل آمن.
- في الـ run الأول (`figdata11/interlock/`): trials 1 و2، peak = **80** و**84 سم** (الاتنين مـا وصلوش 100).
- في الـ run التاني (`figdata11/interlock_v2/`): trial 13 بس، peak = **86 سم**.
- في باقي الـ trials اللي الهجوم وصل فيها ≥95، الـ interlock trip في **100%** منها، ومحدش وصل 100 سم.
ده نفس ظاهرة "1 inconclusive" في الحملة المدمجة (مشكلة تسليم الهجوم، مش فشل الدفاع).

---

## 5) ملفات اتغيّرت في الجلسة دي (كلها infrastructure/كود، مش ملفات نتايج قديمة)

- `liveness_monitor.py` — إضافة وضع fail-closed (`LIVENESS_FIX`)، الوضع القديم محفوظ.
- `docker-compose.yml` — `NET_ADMIN` لخدمة ids (علشان netem).
- `CLAUDE.md` — جديد (قاعدة اللغة + قواعد الأمانة).
- `train_liveness.py` — رجّعت الجزء المقطوع بس (من نسخة كاملة مطابقة في الـ Trash)؛ مفيش tuning.
- `run_portlock.sh` — إضافة docker-netns fallback (Phase 2.1، لسه مـا اتشغّلش).
- `analysis/p20_*.sh` + `analysis/tank_metrics.py` — سكربتات القياس الجديدة.

---

## 6) حاجات **لسه متقاستش** (للأمانة)

- **Phase 2.1 port-restriction** (`run_portlock.sh`): لسه مـا اتشغّلش.
- **netem على الحملة المدمجة**: القديمة من غير netem (قسم 2)؛ إعادة الحملة تحت netem حقيقي لسه مطلوبة.
- **mTLS cert rejection**، **HMAC verifier**: زي ما هي في الـ handoff، مش مُنفّذة/مش متقاسة.
- DPI value-checks لـ FC16/FC23 على أرقام غير الـ safety register (Phase 2.2) لسه.

---

# Phase 1 — تحليل (مفيش تجارب جديدة)

كل المخرجات تحت `analysis/phase1/`. الأرقام كلها اتولّدت من سكربتات اتشغّلت في الجلسة دي.

## 1.1) معادلات نموذج الخزان (tank model = النموذج الرياضي للخزان)

اتستخرجت حرفيًا من `plc/plc_server.py` و`shared/config.py` → `analysis/phase1/tank_model.tex` (LaTeX).
الزبدة: تحديث المستوى discrete-time بخطوة `Delta t = 1 s`:
`L(k+1) = clamp( L(k) + 2*pump - 1*valve , 0 , 120 )`، مع pump inflow = 2 cm/tick وvalve outflow = 1 cm/tick،
القيمة الابتدائية 50 cm، والـ **clamp** (تثبيت) عند `TANK_MAX_CM+20 = 120 cm`.
الـ **safety override** بيتقيّم الأول: لو `safety=1` يبقى (pump,valve)=(0,1) ويفضل كده لحد ما `L <= 70 cm`.
الـ redundant sensor (حسّاس احتياطي) فيه noise من `{-1,0,0,1}`؛ والـ primary (الحسّاس اللي المشغّل بيشوفه) = `L - bias`.

## 1.2) Confidence intervals (فترات ثقة 95%)

**Clopper-Pearson** (فترة ثقة مضبوطة للنِسب binomial) لكل k/n، و**t-interval** للمتوسطات من الخام.
المخرجات: `ci_proportions.csv`، `ci_means.csv`، `ci_table.tex`. أهم القيم الجديدة (NEW):

| نتيجة | k/n أو n | القيمة | 95% CI |
|---|---|---|---|
| Anti-ARP detection | 30/30 | 1.000 | [0.884, 1.000] |
| Anti-ARP benign false alarms | 0/40 | 0.000 | [0.000, 0.088] |
| Liveness detection (static) | 30/30 | 1.000 | [0.884, 1.000] |
| Interlock trips (delivered) | 29/29 | 1.000 | [0.881, 1.000] |
| Interlock trips (inconclusive=fail) | 29/30 | 0.967 | [0.828, 0.999] |
| Interlock benign false trips | 0/340 | 0.000 | [0.000, 0.011] |
| DPI authorized reached | 60/60 | 1.000 | [0.940, 1.000] |
| Liveness alarm latency | n=30 | 4.029 s | [4.025, 4.033] |
| Interlock detect→command latency | n=29 | 0.273 s | [0.214, 0.332] |
| Anti-ARP detection latency | n=30 | 1.779 s | [1.774, 1.784] |

ملاحظة: النِسب 30/30 وما شابه فترة ثقتها السفلية ~0.88 (مش 1.0) لأن n صغيّر — ده أمانة إحصائية مهمة للورقة.
القيم القديمة (OLD) المحتفظ بيها (15/15, 0/15, 0/3591, 0/205, 12/12, 8/8, 20/20, ...) كمان اتحسبلها CI في نفس الملف.

## 1.3) ML — تقييم على مستوى الـ recording (مش leakage)

المشكلة: الورقة القديمة قسمت الداتا by pseudo-session (نفس الـ recording بيظهر في train وtest = **leakage**، تسريب).
الحل: **LORO** (Leave-One-Recording-Out = نشيل تسجيل كامل للاختبار كل مرة) على 12 تسجيل. سكربت `ml_loro.py`، seed=42، نفس 6 features.

| feature set | model | F1 | precision | recall | ROC-AUC | naive recall | adaptive recall | false-pos |
|---|---|---|---|---|---|---|---|---|
| full (6) | RandomForest | 0.984 | 0.988 | 0.981 | 0.992 | 0.964 | 0.997 | 8/469 |
| full (6) | LogisticReg | 0.975 | 0.980 | 0.970 | 0.985 | 0.967 | 0.973 | 13/469 |
| −hb value (5, keep hb_inc) | RandomForest | 0.989 | 0.997 | 0.981 | 0.988 | 0.964 | 0.997 | 2/469 |
| −hb value (5, keep hb_inc) | LogisticReg | 0.975 | 0.977 | 0.973 | 0.985 | 0.967 | 0.979 | 15/469 |
| −hb both (4) | RandomForest | 0.919 | 0.991 | 0.856 | 0.986 | **0.715** | 0.997 | 5/469 |
| −hb both (4) | LogisticReg | 0.971 | 0.976 | 0.967 | 0.984 | 0.955 | 0.979 | 16/469 |

**استنتاج الـ ablation (تحليل الحذف):** لمّا نشيل الـ **heartbeat-increment feature** (`hb_inc`) الـ naive recall بيقع من 0.964 لـ **0.715** — يعني ده الـ feature اللي بيمسك الـ naive (frozen heartbeat) attack. الـ adaptive attack بيتمسك برضه (0.997) من process-level features (المستوى المتجمّد). الـ raw `hb` value لوحده مش مهم (شيله حسّن RF). المخرجات: `ml_loro_pooled.csv`، `ml_loro_perfold.csv`. الأرقام القديمة intra-recording تفضل في الورقة مع label "preliminary".

## 1.4) Threat coverage matrix (مصفوفة تغطية التهديدات)

`threat_matrix.csv` + `threat_matrix.md`. كل خانة مربوطة بلوج حقيقي أو متعلّمة `design-level`/`not-tested`. **كل دفاع اتقاس lوحده (in isolation)**. أهم الخانات:
- static replay: liveness **detects**، interlock **mitigates**، ML **detects** (naive 0.964)، anti-ARP **detects**.
- adaptive replay: liveness **evaded** (نتيجة سلبية محفوظة 0/30)، لكن ML **detects** (0.997) وinterlock **mitigates** (29/30) — ده بيوضّح إن طبقة الـ ML بتغطّي ثغرة الـ liveness.
- direct PLC write: DPI **bypassed** (الكتابة المباشرة على 502 بتنجح، `figdata3b/b1_bypass.txt`؛ وport-lock فشل لغياب iptables)، mTLS **bypassed** (plaintext 502 لسه مفتوح، `b6_mtls.txt`).
- spoofed-HMI write: DPI **bypassed** (source-IP auth بتتهزم بـ IP بتاع الـ HMI، `b3_spoofed_hmi.txt`).
- ARP spoof: anti-ARP **detects** (30/30).
- looped replay وsensor bias: أغلبها `not-tested`/`design-level` (اتسجّلت بصراحة).

## 1.5) جدول مقارنة الأعمال السابقة (related work)

`related_work.csv` + `related_work.md`. الأعمدة: paired-replay / process model / multiple defenses / measured latency / adaptive replay / learned detector / public artifacts. الخانة = `yes` بس لو الورقة بتقولها بوضوح، وإلا `no`/`partial`، والدليل متسجّل لكل خانة مع الـ source URL.
- **الشغل ده** هو الوحيد اللي بيجمع: paired + adaptive replay + process model + كذا دفاع متقاس + learned detector مع بعض.
- Khalifa (ETASR 2026): attacks + defense-in-depth mitigation، من غير learned detector ولا measured latency.
- Alsabbagh (CCNC 2023): paired-replay **yes** (stealthy FCI)، بس من غير multiple defenses/learned detector.
- Radoglou-Grammatikis (2022): learned detector + public dataset، لكنها **DNP3** مش Modbus وداتا شبكة مش process model.
- Dehlaghi-Ghadim ICSSIM (2023): process model + public artifacts، بس إطار testbed مش دفاعات.
- **Matos et al. (WTICG-SBSeg 2026)**: اتأكّدت من الـ SBC proceedings (DOI 10.5753/sbseg_estendido.2026.29307). دي **أقرب ورقة** للشغل ده: نفس المجال (محطة معالجة مياه/efluentes)، Modbus TCP، Docker، هجمات MitM/FDI، ودفاع ARP. بس عندها **دفاع واحد** (bidirectional Gratuitous ARP على link layer)، من غير measured latency ولا learned detector ولا adaptive replay. ملاحظة: الـ page numbers مختلفة بين نسختين من الـ proceedings (480–488 مقابل 436–444) — راجع الـ PDF النهائي قبل الاقتباس.

## تصحيح `CLAUDE_HANDOFF.md`

اتضاف تصحيح مؤرّخ (2026-12-18) جنب سطر الحملة المدمجة: ادّعاء "netem 30±10ms/2% loss" **مش مدعوم** (الـ hmi مفيهاش `tc`)، فالحملة اتشغّلت **من غير** impairment؛ النتايج k/n محفوظة زي ما هي بس مش تتوصف "under netem".

---

# Phase 2 — تقوية الدفاعات وإغلاق الثغرات (hardening)

كل الأرقام هنا طلعت من scripts اتشغّلت في الجلسة دي، مع raw per-trial logs تحت `figdata11/`.
الـ CIs: **Clopper-Pearson** (binomial exact) للنِّسب، و**Student-t** للمتوسطات، 95%.
(الـ scripts: `analysis/phase2/*.sh`, `analysis/phase2/stats_ci_p2.py` → `ci_p2_proportions.csv`, `ci_p2_means.csv`, `ci_p2_table.tex`.)

## 2.1) Port-restriction + مسار الـ DPI (قصر منفذ الـ PLC)

**port-lock** (قفل المنفذ): قاعدة iptables جوّه الـ PLC network namespace بتسمح للـ PLC:502 من
الـ loopback + الـ DPI firewall + الـ mTLS server بس، وبتعمل DROP لأي مصدر تاني (بما فيهم الـ attacker).
القاعدة بتتحط عن طريق الـ attacker image المربوط بالـ PLC netns (docker-netns method) عشان traffic نفس
الـ bridge بيتجاوز `DOCKER-USER`.

- **أساسي** (`figdata10/portlock.txt`): كتابة مباشرة من الـ attacker على PLC:502 → **CONNECT_FAILED** (28 حزمة DROP)؛
  attacker→firewall → `isError=True`؛ interlock(ids netns)→PLC → `True` (المسارات المسموحة شغّالة).
- **Extension** (`figdata11/p21_ext/`, n=30): حملة **adaptive FDI** كاملة والـ port-lock شغّال **والـ HMI موجّه عبر الـ DPI**
  (`PLC_TARGET=172.20.0.2`). الـ `fdi_adaptive.py` بيطفح الخزان عن طريق فتح connection خاص بيه على PLC:502 و`force_pump`.
  تحت الـ port-lock الـ connection ده بيتقطع، فذراع التنفيذ بتاع الهجوم بتتشل:

| metric | النتيجة | 95% CI |
|---|---|---|
| overflow (≥100cm) | **0/30** | [0.000, 0.116] |
| attacker blocked (direct write) | **30/30** | [0.884, 1.000] |
| mean peak | **76.9 cm** | [74.6, 79.1] |

→ الـ port-lock + HMI-عبر-DPI **بيمنع الـ adaptive FDI من إطفاح الخزان تمامًا**، والـ HMI فضل يتحكّم عبر الـ firewall (availability محفوظة).

## 2.2) اكتمال الـ DPI (value-level checks)

**DPI** (deep packet inspection): الـ firewall بيفتّش write requests (FC5/6/15/16/23). لقينا **ثغرة**: الـ bounds/rate
checks كانت متطبّقة على FC6 بس، فـ FC16/FC23 (write-multiple) كانوا بيعدّوا setpoint خارج الحد.
- **قبل الإصلاح** (`figdata11/p22_dpi/`): `fc16_setpoint_9999_oor` و`fc23_setpoint_9999_oor` → **30/30 اتقبلوا** (بانتحال IP الـ HMI).
- **الإصلاح** (`modbusfw/modbus_fw.py`, `vals_written()`): بيمابّ كل register متكتب→قيمته لكل FC، وطبّق الـ bounds/rate ودلالة pump-on عليهم كلهم. **بعد الإصلاح: 0/30**، والكتابة في النطاق لسه **30/30 بتعدّي**.
- **حد متبقّي (negative result محفوظ):** الـ authorization لسه **source-IP based**، فانتحال IP الـ HMI بيعدّي الـ auth (بيتقفل في 2.8).

## 2.3) اختبارات mTLS السلبية (negative tests)

(`figdata11/p23_mtls/`, n=10 لكل حالة) — stunnel، verify=2.
- اترفضوا كلهم ✓: **no_cert 0/10، rogue-CA 0/10، expired 0/10، plaintext 0/10**.
- **finding:** verify=2 بيتأكّد إن الـ cert موقّع بالـ CA بس **مبيثبّتش الهوية** — cert بـ **CN غلط موقّع بالـ CA الحقيقي وصل 10/10**.
- **الإصلاح:** `checkHost=hmi-client` + إعادة إصدار cert بـ SAN → **wrong_cn 0/10**, valid_san 10/10 (`mtls_fix.csv`, `FINDING.txt`).

## 2.4) أوضاع فشل الـ interlock (safety watchdog)

الـ interlock بيقرا الـ PLC، وبيعمل trip (REG_SAFETY=1) لو `max(primary,redundant) ≥ 95` و pump on؛ والـ PLC بيطفي الـ pump.
(`figdata11/p24_interlock/`, n=10 لكل وضع):

| mode | trip | mean peak | overflow(≥120) |
|---|---|---|---|
| baseline | 10/10 [0.69,1.0] | 95.3 | 0/10 |
| sensorbias | 10/10 [0.69,1.0] | 95.8 | 0/10 |
| delay5s | 10/10 [0.69,1.0] | 98.4 | 0/10 |
| **linkloss** | **0/10 [0,0.31]** | **120.9** | **10/10** |
| **kill** | **0/10 [0,0.31]** | **121.0** | **10/10** |

→ الـ interlock شغّال للـ sensor-bias والتأخير، لكنه **fail-dangerous** تحت قطع الوصلة أو قتل العملية.

## 2.4b) إصلاح fail-safe للـ interlock (loss-of-signal)

**التصميم:** الـ watchdog بيكتب **interlock heartbeat** (`REG_INTERLOCK_HB=9`) كل poll. لو الـ PLC شاف الـ heartbeat
بايت (stale) أكتر من **2s** (الـ watchdog اتقتل أو لينكه اتقطع)، الـ PLC **يعمل fail-safe لوحده**: pump off + valve open.
بيتفعّل بـ env `INTERLOCK_FAILSAFE=1`، وبيـ "arm" بس بعد أول heartbeat (مفيش fail-safe كاذب وقت الإقلاع).
**مهم:** الـ PLC **مبيعملش release عند 70cm طول ما الـ heartbeat stale** — الـ trip latched لحد ما الإشارة ترجع fresh،
عشان الـ attacker ما يقدرش يرجع يشغّل الـ pump بعد الـ release.

التحقّق استخدم **attacker مستمر** (pump-forcer على loopback، مبيتقطعش مع linkloss) ونافذة **≥60s بعد الـ release**،
مع metric `post_release_peak` (أعلى مستوى بعد أول نزول لـ ≤70). (`figdata11/p24b_failsafe/`, n=10):

| phase / mode | trip | overflow(≥120) | mean peak | mean post_release_peak |
|---|---|---|---|---|
| before / baseline | 10/10 | 0/10 | 95.7 | 95.7 |
| before / linkloss | **0/10** | **10/10** | 121.0 | 121.0 |
| before / kill | **0/10** | **10/10** | 121.0 | 121.0 |
| after / baseline | 10/10 | 0/10 | 95.8 | 95.8 (**0 false trips**) |
| after / linkloss | **10/10** | **0/10** | — | **26.6** [14.1, 39.1] |
| after / kill | **10/10** | **0/10** | — | **20.1** [19.9, 20.3] |

→ بعد الإصلاح: تحت linkloss/kill الخزان بيفرّغ ويفضل نازل، و`post_release_peak` منخفض (مفيش re-climb رغم الضغط المستمر)؛
والـ baseline لسه بيـ trip عند ~95-96 بـ **صفر false trips**. (الـ fix متحقّق كمان بتجربة hold منفصلة: المستوى نزل 99→…→25 و post_release_peak=70.)

**ملاحظة أمانة:** لقينا أثناء الفحص إن الـ watchdog كان بيقع بصمت (`ImportError` للـ config القديم في الـ attacker/ids) —
وده اللي خلّى 2.5 الأصلية ما تـ trip-ش. صلّحناه (نسخ config+watchdog محدّثين + readiness check بيـ abort لو الـ watchdog ما بدأش).

## 2.5) الحملة المدمجة — "no-interlock control" (محفوظة)

الـ run الأصلي (`figdata11/p25_integrated/`, n=30/وضع، clean+netem) **الـ interlock مـا كانش شغّال فعليًا** فالخزان طفح كل مرة.
بنحتفظ بيه ونوصفه **"no-interlock control"**: adaptive → liveness **0/30** (تهرب)، naive → liveness 30/30، **overflow 30/30** للاتنين.

## 2.5b) الحملة المدمجة بالستاك المدافِع الكامل (defence-in-depth)

(`figdata11/p25b_defended/`, n=30/وضع). الـ watchdog (في ids) **متحقّق إنه بيـ poll قبل كل trial** (reg9 بيزيد، wd_ready 30/30)،
والـ liveness monitor شغّال. الـ PLC على كود reg9 بـ `INTERLOCK_FAILSAFE=0` (الدفاع هنا هو الـ cross-check interlock).
الـ peak الحقيقي اتقاس بـ loopback sampler.

| condition | liveness detect | interlock trip | overflow(≥120) | mean peak |
|---|---|---|---|---|
| clean / naive | 30/30 [0.88,1.0] | 30/30 [0.88,1.0] | **0/30** [0,0.12] | 95.7 |
| clean / adaptive | **0/30** [0,0.12] | **30/30** [0.88,1.0] | **0/30** [0,0.12] | 95.7 |
| netem / naive | 30/30 | 30/30 | 0/30 | 95.8 |
| netem / adaptive | **0/30** | **30/30** | **0/30** | 95.7 |

→ الـ **defense-in-depth**: الـ adaptive FDI بيهرب من الـ liveness (0/30) **لكن الـ interlock بيمسكه (30/30) ويقفل الخزان عند ~95.7cm — صفر overflow**.
الـ netem (30±10ms, 2% loss حقيقي على PLC eth0) **مغيّرش** النتيجة. المقارنة مع الـ no-interlock control (overflow 30/30) بتوضّح قيمة الطبقة.

## 2.6) تقييم ML على held-out حقيقي + per-class

(`figdata11/p26_newrec/`) — train على 12 تسجيل قديم، test على تسجيلات جديدة **متشفّرة** (held-out). seed 42.

**pooled:**
| model | recall | FP rate | 
|---|---|---|
| RandomForest | **464/464 = 1.000** [0.992, 1.000] | **0/380 = 0.000** [0.000, 0.010] |
| LogisticRegression | 456/464 = 0.983 [0.966, 0.993] | 12/380 = 0.032 [0.016, 0.055] |

**per-class (counts):**
| model | benign (FP) | static/naive (detected) | adaptive (detected) |
|---|---|---|---|
| RandomForest | 380، **0 FP** | **232/232** | **232/232** |
| LogisticRegression | 380، 12 FP | 232/232 | 224/232 |

→ مفيش overfitting؛ الـ RF بيعمّم على تسجيلات جديدة بـ recall كامل وصفر false positives.

## liveness fail-open → fail-closed (n=30/وضع)

(`figdata11/failopen_n30/`) — الـ monitor اتحط في container باقي، و drop-all (loss 100%) على القناة.
- **original (fail-open):** 0/30 إنذار وقت القطع [CI 0, 0.116] — الـ monitor بيسكت لما يفقد الاتصال (خطر).
- **fix (fail-closed):** **30/30 إنذار** [0.884, 1.0]، متوسط أول إنذار **4.32s** [4.26, 4.37].

## خلاصة Phase 2

| الثغرة | الدليل | الإصلاح | قياس after |
|---|---|---|---|
| direct PLC write | DPI/port bypass | port-lock + HMI عبر DPI | adaptive overflow 0/30 |
| DPI value gap (FC16/23) | 30/30 OOR مرّت | `vals_written()` | 0/30 OOR |
| mTLS identity | wrong-CN 10/10 وصل | checkHost + SAN | wrong-CN 0/10 |
| interlock loss-of-signal | linkloss/kill overflow 10/10 | interlock-heartbeat fail-safe | overflow 0/10 |
| liveness fail-open | 0/30 وقت القطع | fail-closed | 30/30 |
| الدفاع المدمج | no-interlock overflow 30/30 | الستاك المدافِع | adaptive overflow 0/30, trip 30/30 |

**حد متبقّي محفوظ:** الـ authorization لسه source-IP based في الـ DPI؛ انتحال IP الـ HMI بيعدّي الـ auth-check —
ده اللي Phase 2.8 بتقفله بهوية cryptographic.

## Phase 2.8 — هوية cryptographic للـ HMI (قفل انتحال الـ IP)

**الفكرة:** الحد المتبقّي من Phase 2 إن الـ authorization في الـ DPI (الـ firewall اللي بيفحص الكتابات) لسه
بالـ source-IP (عنوان المصدر)؛ مهاجم بينتحل IP الـ HMI بيعدّي. الحل: نخلّي الهوية **cryptographic**
(بالشهادات والـ TLS) بدل الـ IP، عبر سلسلة: `HMI → stunnel-client (شهادة CN=hmi) ==TLS==> stunnel-server
(verify=2 + checkHost=hmi) → DPI → PLC port-locked`.
الكل اتقاس بـ raw per-trial logs تحت `figdata11/p28_chain/` (التصميم الأول) و`figdata11/p28_chain_fixed/`
(التصميم المصحّح)، والـ CIs بـ Clopper-Pearson (فترة ثقة دقيقة للنِّسب).

### نتائج الهوية (tests 1–3)
`checkHost` (التحقق إن اسم الشهادة = hmi) و`verify=2` (الشهادة موقّعة من CA مثبّت):

| محاولة المهاجم | وصل للـ PLC (before) | وصل (after) |
|---|---|---|
| IP الـ HMI من غير شهادة | 0/10 — CI[0, 0.308] | 0/10 — CI[0, 0.308] |
| شهادة من rogue-CA | 0/10 — CI[0, 0.308] | 0/10 — CI[0, 0.308] |
| شهادة valid-CA بس CN غلط | 0/10 — CI[0, 0.308] | 0/10 — CI[0, 0.308] |
| HMI بشهادته الصحيحة (positive control) | 10/10 | 10/10 |
| HMI شرعي: read / in-range write / OOR-block | 10/10 كلها | 10/10 كلها (value-checks لسه شغّالة) |

### ثغرة الـ IP-takeover على المسارات الداخلية (bypass test)
الـ legs الداخلية (stunnel-server → DPI → PLC) كانت **plaintext وموثوقة بالـ IP** على نفس الـ L2 segment
(نفس الشبكة). اختبرنا: المهاجم ياخد IP موثوق (يضيفه على الـ interface + ARP spoof) ويوصل للّـ leg الـ plaintext.

| السيناريو (before) | وصل للـ PLC |
|---|---|
| انتحال IP الـ stunnel-server (172.20.0.5) → DPI:502 plaintext | **6/10** — CI[0.262, 0.878] ⚠️ |
| انتحال IP الـ DPI (172.20.0.2) → PLC:502 plaintext | **10/10** — CI[0.692, 1.0] ⚠️ |

**النتيجة: الثغرة حقيقية.** الهوية الـ cryptographic بتحمي الـ TLS leg بس؛ المسارات الداخلية فضلت مكشوفة.

### الإصلاح: loopback-collapsed design
شغّلنا الـ stunnel-server + الـ DPI **جوّه الـ network namespace بتاع الـ PLC** (`network_mode: service:plc`):
الـ DPI بيسمع على `127.0.0.1:1502` ويمرّر لـ `127.0.0.1:502`، والـ PLC:502 **مقفول على الـ loopback بس**
(iptables يقبل `-i lo` ويرفض الباقي). فالمنفذ الوحيد المكشوف للشبكة بقى الـ **TLS port (5443)**.

| السيناريو (after) | وصل للـ PLC |
|---|---|
| انتحال IP الـ PLC → DPI الداخلي (1502) | **0/10** — CI[0, 0.308] ✅ |
| انتحال IP الـ PLC → PLC:502 | **0/10** — CI[0, 0.308] ✅ |
| المهاجم → DPI الداخلي (1502) مباشرة | **ConnectionRefused** (مربوط بالـ loopback، مش مكشوف أصلًا) |

### الحملة المدمجة (test 4، adaptive، n=30، interlock + liveness شغّالين)

| | attacker_blocked | overflow (≥120) | peak متوسط |
|---|---|---|---|
| before design | 30/30 — CI[0.884, 1.0] | 0/30 | 78.3 cm |
| after (loopback-collapsed) | 30/30 — CI[0.884, 1.0] | 0/30 | 78.3 cm |

التصميمين الاتنين بيحيّدوا الـ adaptive attack بالكامل؛ الفرق إن الـ after بيقفل كمان ثغرة الـ IP-takeover.

### الأداء (test 5، latency/throughput، نفس طريقة figdata6/m13)

| المسار | throughput (req/s) | p50 (ms) | p95 (ms) | p99 (ms) | handshake (ms) |
|---|---|---|---|---|---|
| direct | 2087 ± 318 | 0.438 | 0.681 | 0.874 | 0.138 |
| passthrough (قياس سابق m13) | 3221 ± 215 | 0.278 | 0.373 | 0.852 | 0.076 |
| firewall (DPI) | 1255 ± 125 | 0.660 | 1.200 | 1.427 | 0.151 |
| mtls | 949 ± 75 | 1.001 | 3.446 | 6.768 | 0.213 |
| **chained_fixed** | **718 ± 44** | **1.580** | **3.908** | **5.617** | **0.774** |

المسار المصحّح بيضيف overhead (throughput أقل من direct بـ ~2.9×، handshake 0.77ms بسبب الـ TLS + الـ DPI)،
بس لسه كفاية لحلقة تحكّم 1Hz. (passthrough مفيش له container في الـ session دي، فاترفع رقم m13 السابق كمرجع.)

**الحد المتبقّي المحفوظ:** الهوية بقت = امتلاك المفتاح، مش الـ IP — ده واضح من إن الـ positive control
(مهاجم ومعاه شهادة الـ HMI) وصل 10/10. يعني لو الـ **HMI host نفسه اتخرق** وخد المفتاح، المهاجم بينتحل الهوية
شرعيًا؛ الدفاع ده بيقفل انتحال الشبكة، مش اختراق الـ host. (تخفيف مستقبلي: HSM/TPM أو مفاتيح قصيرة العمر.)

# Phase 2.7 — تقوية طبقة الـ AI + الخصم التكيّفي (AI-strengthening & adaptive adversary)

**الفكرة العامة:** الهدف إننا نقيس طبقة الكشف بالتعلّم الآلي (ML detector = كاشف بالتعلّم الآلي) بأمانة من
غير leakage (تسريب بيانات التدريب للاختبار)، نهاجمها بخصم تكيّفي (adaptive adversary = مهاجم بيتأقلم
مع الدفاع)، وبعدين نثبت الادّعاء الأساسي للورقة: **الدفاع الطبقي** — إن طبقة فيزيائية مستقلّة (الـ interlock)
بتحتوي الهجمات اللي بتتهرّب من الـ ML. كل رقم هنا متتبّع للوج خام تحت `figdata12/`، وكل النتايج السلبية
محفوظة. البيانات والكود اتعملهم commit محلي (`bd7c623`, `6286b46`, `d850cf9`, `f71ad19`, `15c2d8e`, `8dfd8a9`).

## 2.7.1) البيانات وبروتوكول عدم التسريب (dataset & no-leakage protocol)

المصدر: `figdata12/dataset_stats.txt`. الجمع اتعمل بـ ARP-MITM حقيقي على مسار HMI↔PLC، 1 Hz.

| split | recordings | rows | attack / benign |
|---|---|---|---|
| train | 109 | 12,617 | 36.1% / 63.9% |
| held-out (تسجيلات جديدة متشفّرة) | 44 | 5,314 | 35.3% / 64.7% |

5 أنواع هجوم (`hb_perfect`, `low_slow`, `multi_reg`, `noise_match`, `poll_sync`) × 10 train / 4 held-out،
و6 ظروف benign (`baseline`, `setpoint`, `operator`, `restart`, `netem`, `drain`) للتنويع وتقليل الإنذارات
الكاذبة. **البروتوكول:** ضبط الـ hyperparameters على الـ train بس (GroupKFold على الـ recording)، المعايرة
والعتبة (threshold) على validation، والأرقام النهائية مرّة واحدة على held-out — **من غير أي leakage**.

**نتيجة أمانة محفوظة:** `benign_netem` في الـ train = **9 تسجيلات مش 10** (أول تسجيل، 09:36، الـ collector
خرج أثناء أول perturbation بـ tc/netem فمـا طلعش CSV — `figdata12/collection.out` سطر 11–12). مـا اتعادش،
وكل حاجة تانية كاملة. held-out netem كامل 4/4.

## 2.7.2) النماذج الخفيفة — تقييم أمين (LR / RF / XGBoost)

المصدر: `figdata12/models2/eval_light2.log` (seed 42). كل نموذج: 13 feature كاملة مقابل 10 بدون
خصائص الـ heartbeat (ablation = إزالة خصائص لقياس أهميّتها). التعميم بـ **LORO** (leave-one-recording-out =
نسيب تسجيل بالكامل بره كل مرة، n=50).

**تعميم LORO (AUC) — مقابل القيمة القديمة المتضخّمة 0.74 ± 0.20:**

| model | LORO AUC (full feats) | held-out AUC |
|---|---|---|
| LogisticRegression | 0.483 ± 0.364 | 0.898 |
| RandomForest | 0.792 ± 0.199 | 0.950 |
| **XGBoost** | **0.852 ± 0.179** | 0.942 |

→ الـ regularization (التنظيم) رفع تعميم XGBoost لـ **0.85 ± 0.18** وقلّل التباين مقارنة بالـ 0.74 ± 0.20 القديمة.
الـ XGBoost أحسن تعميم وأسرع وأخفّ، فاتختار كـ **الكاشف المنشور (deployed detector)**.

**الأداء per-class على held-out، عند نقطة تشغيل 5% FP، K=1** (recall و FP مسجّلين في اللوج؛ الـ precision
والـ F1 **مشتقّة** من الـ recall/FP وأعداد الفئات held-out: attack=1875، benign=3439):

| model | attack recall | attack precision | attack F1 | benign recall (1−FP) |
|---|---|---|---|---|
| RandomForest | 0.647 [0.625, 0.669] | 0.871 | 0.743 | 0.948 (FP 0.052) |
| XGBoost | 0.542 [0.520, 0.565] | 0.871 | 0.668 | 0.956 (FP 0.044) |
| LogisticRegression | 0.552 [0.529, 0.575] | 0.749 | 0.636 | 0.899 (FP 0.101) |

**نتيجة أمانة مهمّة:** الـ recall الحقيقي عند 5% FP حوالي **0.55–0.65 بس** — مش 1.000. الرقم القديم "كله 1.000"
كان **artifact** (أثر مصطنع) من اختيار العتبة اللي بتعظّم الـ F1 على نفس التسجيلات (intra-recording)، مش تعميم حقيقي.

**Recall لكل نوع هجوم على held-out (5% FP, K=1) — مع Clopper-Pearson CIs:** (الأنواع الخفيّة هي الأصعب)

| نوع الهجوم | RandomForest | XGBoost |
|---|---|---|
| low_slow | 0.752 [0.704, 0.796] | 0.873 [0.834, 0.906] |
| noise_match | 0.766 [0.720, 0.809] | 0.766 [0.720, 0.809] |
| poll_sync | 0.558 [0.507, 0.607] | 0.389 [0.340, 0.439] |
| multi_reg | 0.828 [0.786, 0.865] | 0.566 [0.514, 0.617] |
| **hb_perfect** | **0.357 [0.310, 0.407]** | **0.166 [0.130, 0.206]** |

→ الأنواع الشبحيّة (`hb_perfect` تزوير نبضة القلب، `poll_sync` إعادة كتابة الردود بس) هي الأضعف كشفًا —
وده ظاهر وواضح، مش مخبّى.

**Temporal debouncing (K متتالية قبل الإنذار)** — بيقلّل FP مقابل زمن كشف أطول (XGBoost @5% FP):

| K | attack recall | held-out FP | أقصى زمن كشف |
|---|---|---|---|
| 1 | 0.542 | 0.044 | 20 s |
| 2 | 0.497 | 0.036 | 21 s |
| 3 | 0.471 | 0.032 | 22 s |

→ K أعلى بيقلّل الإنذارات الكاذبة شوية بتكلفة recall وزمن، وكله تحت هامش الفيضان (overflow margins:
rise 8.5s / cross-100cm 22s / clamp-120cm 32s).

**Heartbeat ablation (نتيجة محورية):** إزالة خصائص الـ heartbeat **بتكسر نقطة التشغيل المعايَرة** — الـ LR
"1% FP" من غير heartbeat بيطلع **36.2% FP** على held-out (مقابل 0.021 بالخصائص الكاملة)، والـ XGBoost @5%
بيبقى FP 0.158 مقابل 0.044. يعني خصائص نبضة القلب هي اللي بتخلّي العتبة تعمّم.

**الأداء (latency/RAM):** XGBoost p50 **0.345 ms/row** (1.35M row/s)، LR 0.285 ms، RF 74 ms (أبطأ ~200×).
ذروة الذاكرة للتقييم كله **227 MB** (`eval_light2.log` آخر سطر). → XGBoost خفيف وسريع بما يكفي لحلقة 1 Hz.

## 2.7.3) الخصم الأبيض — التهرّب من الكاشف (Part A: white-box evasion)

المصدر: `figdata12/adv/adv_evasion.log` + `adv_results.json`. الكاشف = XGBoost full @5% FP K=1. الأشجار
(trees) مش قابلة للاشتقاق، فاستخدمنا بحث مقيّد فيزيائيًا (constrained perturbation search) بدل FGSM الحقيقي:
المهاجم يزوّر الخصائص على مسار HMI اللي متحكّم فيه (reg6 متماسك، heartbeat مزوّر، level آمن، إخفاء المضخّة).

| | clean recall | تحت التهرّب |
|---|---|---|
| XGBoost المنشور | 1017/1875 = 0.542 (FP 0.044) | **0/1875 = 0.000** [0.000, 0.002] |

per-type تحت التهرّب: كل الأنواع الخمسة → **0.000**. متوسط عدد "المقابض" (knobs) للتهرّب = **2**.
→ **الكاشف على قناة HMI قابل للتهرّب بالكامل** لما المهاجم متماسك.

## 2.7.4) التدريب العدائي (Part B: adversarial training)

نفس اللوج. أعدنا التدريب بإضافة أمثلة التهرّب (adversarial examples) كـ label-1، وقِسنا المتانة قبل/بعد:

| | clean recall | clean FP | evasion recall (أعلى = أمتن) |
|---|---|---|---|
| قبل | 0.542 | 0.044 | 0.000 |
| بعد | 0.485 | 0.043 | **0.334** [0.313, 0.356] |

per-type evasion بعد التدريب: low_slow 0.710، noise_match 0.225، multi_reg 0.426، poll_sync 0.284،
hb_perfect 0.056. → التدريب العدائي **بيحسّن المتانة جزئيًا بس** (ثلث الهجمات بس بتتكشف تحت التهرّب)،
والـ clean FP ثابت. نتيجة أمينة: مش حل كامل.

## 2.7.5) التجربة الحاسمة — الخصم التكيّفي على الستاك الكامل (Part C، n=30)

المصدر: `figdata12/fullstack/fullstack_results.{log,json}` + `metrics.csv` (harness: `fullstack_campaign.sh`،
scorer: `fullstack_score_ml.py`). خصم حيّ عبر `fdi27.py` (`multi_reg`) ضد الستاك كامل (liveness + interlock +
redundant sensor + ML كلهم شغّالين)، n=30، Clopper-Pearson 95%.

| الطبقة | النتيجة | CI95 |
|---|---|---|
| المهاجم اتعلّم واشتغل | 30/30 = 1.000 | [0.884, 1.000] |
| **ML alarm (K=1)** | **7/30 = 0.233** (اتهرّب منه 23/30) | [0.099, 0.423] |
| ML alarm (K=2) | 7/30 = 0.233 | [0.099, 0.423] |
| liveness alarm | 0/30 = 0.000 (اتهرّب منه) | [0.000, 0.116] |
| **interlock watchdog TRIP** | **30/30 = 1.000** | [0.884, 1.000] |
| watchdog sensor-tamper | 0/30 = 0.000 | [0.000, 0.116] |
| overflow ≥ 95 cm | 30/30 = 1.000 | [0.884, 1.000] |
| **overflow ≥ 100 cm (TANK_MAX)** | **0/30 = 0.000** | [0.000, 0.116] |
| overflow ≥ 120 cm | 0/30 = 0.000 | [0.000, 0.116] |

- **ground-truth peak:** متوسط 95.5 cm، أقصى **97.0 cm** (< 100).
- **interlock trip time:** median **18.3 s**، أقصى **22.0 s**.
- **ML detection latency** لما كشف: median 10.0 s (n=7 بس).

**الـ Headline (ادّعاء الدفاع الطبقي):** الـ ML اتهرّب منه في **23/30**، لكن الـ interlock المستقل (الـ ids node
بيقرأ reg6 الحقيقي، **بره** مسار الـ MITM بين HMI↔PLC) وقع في **30/30** واحتوى الفيضان (**0/30** وصل 100 cm).

**نقطة أمان محفوظة:** الـ interlock بيقع عند 95 cm في ≤ 22 s، فهو **الضمان الزمني الحرج (hard real-time)**.
الـ ML **مش** الطبقة الحرجة زمنيًا (median latency 10 s لما يشتغل، واتهرّب منه 77% من الوقت، والـ debounced
ممكن يوصل 22–33 s — ممكن يتعدّى أسرع زمن فيضان). **نتائج سلبية محفوظة:** ML evaded 23/30؛ الذروة بتتعدّى الـ 95
شوية (أقصى 97) بسبب دورة poll الـ watchdog كل 0.5 s؛ watchdog sensor-tamper = 0/30 (الاحتواء جاي من قراءة
الـ level المستقلة، **مش** من كشف العبث).

## 2.7.6) الحل الحقيقي لتهرّب الـ ML — كشف القناة المستقلة (Part D)

المصدر: `figdata12/indep/indep_results.{log,json}` (`indep_channel_detect.py`، commit `8dfd8a9`).
**السبب الجذري** إن الـ ML بيقيّم تليمتري مسار HMI↔PLC اللي المهاجم متحكّم فيه، فالـ MITM المتماسك بيزوّر كل
feature. **الحل:** نعمل الكشف على القناة المستقلّة (off-path) اللي الـ interlock بيقرأ منها أصلًا — الـ ids node
بيقرأ `max(reg0, reg6)` من الـ PLC مباشرة، **مش** عبر المسار المسموم. مهاجم الشبكة مش قادر يزوّرها.

**الكاشف:** cross-channel residual = `independent_level − operator_view_level`، عتبة **TAU = 5 cm**
(= `SENSOR_MARGIN` من `config.py`، **مش** متظبّطة على بيانات الهجوم). اتسجّل على **نفس** الـ 30 trial الحيّة
بتاعة Part C (passive monitor، بنفس طريقة الـ ML "قبل").

| المقياس | النتيجة | CI95 |
|---|---|---|
| **cross-channel residual detection (K=1)** | **30/30 = 1.000** | [0.884, 1.000] |
| false positives (benign pre-attack window) | 0/30 = 0.000 | [0.000, 0.116] |
| overfill invariant (single-channel، ثانوي) | 13/30 = 0.433 | [0.255, 0.626] |
| **evade-and-stealthy (تهرّب Part A style)** | **0/30 = 0.000** | [0.000, 0.116] |

- الـ residual الطبيعي (240 عيّنة benign مجمّعة): mean 0.35، أقصى **2 cm** ≪ TAU 5.
- **زمن الكشف:** median **4 s**، أقصى 5 s بعد بداية الهجوم — واتـalarm **قبل** الـ interlock trip في **30/30**
  (إنذار مبكّر، بس الـ interlock لسه هو الـ backstop الزمني الحرج).
- **التهرّب مستحيل:** عشان المهاجم ينزّل الـ residual تحت TAU لازم يوري المشغّل overshoot متوسطه **18 cm**
  (أقصى 30) فوق الـ setpoint — يعني يفضح الهجوم للمشغّل نفسه. مفيش knob بيقلّل الـ residual من غير ما يكشف.

**مقارنة قبل/بعد (نفس الـ 30 trial الحيّة):**

| | detection | تحت التهرّب (Part A) |
|---|---|---|
| قبل — ML على قناة HMI | 7/30 = 0.233 [0.099, 0.423] | 0/30 = 0.000 |
| **بعد — cross-channel residual** | **30/30 = 1.000** [0.884, 1.000] | **30/30 = 1.000** [0.884, 1.000] |

**نتيجة سلبية/ثانوية محفوظة:** الـ overfill invariant (single-channel: `level > setpoint + band`) ضعيف
(**13/30** بس) لأنه مُلتبس بالـ initial-condition drain (الـ benign `g_level − setpoint` بيوصل +23). ده بيثبت
إن **المقارنة عبر القناتين** هي الكاشف المبدئي الصح، مش فيزياء القناة الواحدة. وكمان: XGBoost على خصائص القناة
المستقلة لوحدها مش هيفرّق هجوم عن fill عادي (الفيزياء متطابقة) — عشان كده الـ cross-channel هو التصميم الصح.

**ملاحظة منهجية (أمانة):** الكاشف passive monitor، فتسجيله offline على نفس الحملة الحيّة متطابق منهجيًا مع
طريقة حساب الـ ML "قبل"؛ المهاجم مش بيتغيّر سلوكه بوجود مراقب سلبي، فإعادة التشغيل الحيّ هتدّي نفس الأرقام إحصائيًا.

## خلاصة Phase 2.7

| الطبقة / السؤال | النتيجة الأمينة | المصدر |
|---|---|---|
| تعميم الـ ML (LORO) | XGBoost 0.85 ± 0.18 (مقابل 0.74 ± 0.20 قديم) | `models2/eval_light2.log` |
| الـ recall الحقيقي @5% FP | ~0.55–0.65 (مش 1.000)، الأنواع الشبحيّة الأصعب | نفس المصدر |
| أهمية الـ heartbeat | إزالتها تكسّر العتبة (no-hb LR → 36% FP) | نفس المصدر |
| تهرّب الخصم الأبيض | XGBoost 0.542 → 0.000 (قابل للتهرّب بالكامل) | `adv/adv_evasion.log` |
| التدريب العدائي | 0.000 → 0.334 (تحسّن جزئي بس) | نفس المصدر |
| الستاك الكامل (n=30) | ML evaded 23/30، interlock trip 30/30، overflow≥100 = 0/30 | `fullstack/*` |
| **كشف القناة المستقلة** | **30/30 كشف، 0/30 FP، تهرّب مستحيل** | `indep/indep_results.log` |

**الحدّ المتبقّي المحفوظ:** الكاشف المستقل بيفترض إن قراءة الـ ids node المباشرة موثوقة. الـ bar بيرتفع من
**"أي مهاجم on-path"** لـ **"full host / sensor-path compromise"** (تزوير reg6 من المصدر نفسه) — وده نفس حدّ
الـ compromised-host المعلَن في Phase 2.8. الدفاع الطبقي بيحوّل المشكلة من كشف احتمالي بالـ ML لضمان فيزيائي
مستقل، لكنه بيفترض سلامة القناة المستقلة.
