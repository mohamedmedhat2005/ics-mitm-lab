#!/usr/bin/env python3
# Improved 2-panel tank figure (addresses m23): no-defense vs defended,
# clear residual + time-to-overflow annotation. Reads REAL logs.
import matplotlib; matplotlib.use("Agg")
import matplotlib.pyplot as plt, csv, re, os
plt.rcParams.update({"font.family":"serif","font.size":8.5})

# --- panel A data: no-defense real level (figdata3c/b8_levels.csv) ---
ax_t,ax_L=[],[]
p="figdata3c/b8_levels.csv"
if os.path.exists(p):
    for r in csv.DictReader(open(p)):
        if r["real_level"] not in ("ERR","-1",""):
            ax_t.append(float(r["ts"])); ax_L.append(int(r["real_level"]))

# --- panel B data: defended run (figdata2/tank_wd.txt), level= values ---
bx_L=[]
for q in ("figdata2/tank_wd.txt","figdata3c/tank_wd.txt"):
    if os.path.exists(q):
        for line in open(q):
            m=re.search(r'level=(\d+)',line)
            if m: bx_L.append(int(m.group(1)))
        break
bx_t=[i*1.0 for i in range(len(bx_L))]   # ~1 s poll spacing

fig,(a,b)=plt.subplots(1,2,figsize=(7.0,2.6),dpi=300,sharey=True)

# Panel A: no defense
if ax_t:
    a.plot(ax_t,ax_L,color="#c0392b",lw=1.8,label="real level")
    a.axhline(72,color="#555",ls="--",lw=1.1,label="operator (frozen 72)")
    a.axhline(100,color="#999",ls=":",lw=1.0)
    a.text(ax_t[0],101,"overflow 100 cm",fontsize=6.6,color="#666")
    # time-to-overflow annotation
    tto=next((t for t,L in zip(ax_t,ax_L) if L>=100),None)
    if tto: a.annotate(f"overflow at {tto:.1f}s",xy=(tto,100),xytext=(tto-9,112),
                       fontsize=6.8,arrowprops=dict(arrowstyle="->",color="#c0392b"))
    # residual arrow
    tm=ax_t[len(ax_t)//2]; Lm=ax_L[len(ax_L)//2]
    a.annotate("",xy=(tm,Lm),xytext=(tm,72),arrowprops=dict(arrowstyle="<->",color="#2b6cb0"))
    a.text(tm+0.6,(Lm+72)/2,f"residual\n{Lm-72} cm",fontsize=6.4,color="#2b6cb0")
a.set_title("No defense",fontsize=9); a.set_xlabel("time (s)"); a.set_ylabel("tank level (cm)")
a.legend(fontsize=6.3,loc="lower right")

# Panel B: defended
if bx_L:
    b.plot(bx_t,bx_L,color="#2e7d32",lw=1.8,label="real level")
    b.axhline(95.6,color="#2e7d32",ls="--",lw=1.0); b.text(bx_t[0],96.2,"interlock cap 95.6 cm",fontsize=6.6,color="#2e7d32")
    b.axhline(100,color="#999",ls=":",lw=1.0)
b.set_title("With safety interlock",fontsize=9); b.set_xlabel("time (s)")
b.legend(fontsize=6.3,loc="lower right")

plt.tight_layout(pad=0.4)
fig.savefig("fig1_tank_attack_vs_defended.png",dpi=300,bbox_inches="tight")
fig.savefig("fig1_tank_attack_vs_defended.pdf",bbox_inches="tight")
print("wrote fig1_tank_attack_vs_defended.png  (A points:%d, B points:%d)"%(len(ax_L),len(bx_L)))
