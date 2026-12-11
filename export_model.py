import glob, re, json, os
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.preprocessing import StandardScaler
from sklearn.pipeline import make_pipeline
FEAT=["level","hb","dlevel","hb_inc","roll_std","roll_range"]; ONSET=12; WIN=8
rows=[]
for f in sorted(glob.glob("liv_*.log")):
    b=os.path.basename(f).lower()
    typ="normal" if "normal" in b else ("naive" if "naive" in b else "adaptive")
    seq=0
    for ln in open(f, errors="ignore"):
        m=re.search(r"poll level=(-?\d+) hb=(-?\d+)", ln)
        if m:
            lab=1 if (typ!="normal" and seq>=ONSET) else 0
            rows.append(dict(file=b,label=lab,seq=seq,level=int(m.group(1)),hb=int(m.group(2)))); seq+=1
df=pd.DataFrame(rows).sort_values(["file","seq"]); g=df.groupby("file")
df["dlevel"]=g["level"].diff().fillna(0.0); df["hb_inc"]=g["hb"].diff().fillna(1.0)
df["roll_std"]=g["level"].transform(lambda s:s.rolling(WIN,min_periods=2).std().fillna(0.0))
df["roll_range"]=g["level"].transform(lambda s:s.rolling(WIN,min_periods=2).apply(lambda w:w.max()-w.min(),raw=True).fillna(0.0))
X=df[FEAT].values; y=df["label"].astype(int).values
pipe=make_pipeline(StandardScaler(),LogisticRegression(max_iter=1000,class_weight="balanced")).fit(X,y)
sc=pipe.named_steps["standardscaler"]; lr=pipe.named_steps["logisticregression"]
os.makedirs("results_ai_real",exist_ok=True)
json.dump(dict(features=FEAT,window=WIN,scaler_mean=sc.mean_.tolist(),scaler_scale=sc.scale_.tolist(),
  coef=lr.coef_[0].tolist(),intercept=float(lr.intercept_[0]),threshold=0.5),
  open("results_ai_real/ai_model.json","w"),indent=2)
print("wrote results_ai_real/ai_model.json from",len(df),"rows")
