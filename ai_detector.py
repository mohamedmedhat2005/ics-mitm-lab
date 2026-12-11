import sys, time, json, math, datetime, collections, os
sys.path.insert(0, "/app")
from pymodbus.client import ModbusTcpClient
from shared.config import PLC_IP, MODBUS_PORT, REG_TANK_LEVEL
M=json.load(open("/app/ai_model.json")); FEAT=M["features"]; WIN=M["window"]
MEAN=M["scaler_mean"]; SCALE=M["scaler_scale"]; COEF=M["coef"]; B=M["intercept"]; THR=M.get("threshold",0.5)
WARM=WIN; NEED=2
LABELS={"level":"operator level value","hb":"heartbeat value","dlevel":"level not moving",
        "hb_inc":"heartbeat frozen","roll_std":"level frozen (no variation)","roll_range":"level flat over window"}
os.makedirs("/app/logs",exist_ok=True)
def log(msg):
    line=f"{datetime.datetime.now().isoformat()}  AI-IDS  {msg}"; print(line,flush=True)
    open("/app/logs/ai_detector.log","a").write(line+"\n")
def score(fe):
    sx=[(fe[FEAT[i]]-MEAN[i])/SCALE[i] for i in range(len(FEAT))]
    z=B+sum(COEF[i]*sx[i] for i in range(len(FEAT)))
    contribs=sorted(((COEF[i]*sx[i], FEAT[i]) for i in range(len(FEAT))), reverse=True)
    return 1.0/(1.0+math.exp(-z)), contribs
def why(contribs):
    top=[LABELS[f] for c,f in contribs[:2] if c>0]
    return " + ".join(top) if top else "anomalous pattern"
c=ModbusTcpClient(PLC_IP,port=MODBUS_PORT); c.connect()
log(f"online - LogisticRegression, {len(FEAT)} features, window={WIN} (warmup={WARM})")
levels=collections.deque(maxlen=WIN); pl=ph=None; alerted=False; n=0; ar=0; nr=0
while True:
    res=c.read_holding_registers(REG_TANK_LEVEL,count=6)
    if not res.isError():
        r=res.registers; level,hb=r[0],r[5]; levels.append(level); n+=1
        dlevel=0.0 if pl is None else level-pl; hb_inc=1.0 if ph is None else hb-ph
        if len(levels)>=2:
            m=sum(levels)/len(levels); rs=math.sqrt(sum((v-m)**2 for v in levels)/(len(levels)-1)); rr=max(levels)-min(levels)
        else: rs=rr=0.0
        fe=dict(level=level,hb=hb,dlevel=dlevel,hb_inc=hb_inc,roll_std=rs,roll_range=rr)
        p,contribs=score(fe); pl,ph=level,hb
        if n<WARM: log(f"poll level={level} hb={hb} prob={p:.2f} (warmup)"); time.sleep(1.0); continue
        atk=p>=THR
        if atk: ar+=1; nr=0
        else: nr+=1; ar=0
        if ar>=NEED and not alerted: log(f"ALERT attack detected (prob={p:.2f}) | WHY: {why(contribs)} | level={level} hb={hb}"); alerted=True
        elif nr>=NEED and alerted: log(f"CLEAR back to normal (prob={p:.2f})"); alerted=False
        log(f"poll level={level} hb={hb} prob={p:.2f} verdict={'ATTACK' if atk else 'normal'}")
    time.sleep(1.0)
