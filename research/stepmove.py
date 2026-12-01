# Required Notice: Copyright Matthew Armstrong (https://github.com/The-Dorkknight)
# Licensed under the PolyForm Noncommercial License 1.0.0. No warranty.
# Research script (0.2.7 step-recognition study): reads /tmp/ov/layers.pkl from the overhang test; not part of the plug-in.
import pickle, numpy as np
from shapely.geometry import Point
from shapely.prepared import prep
L=pickle.load(open('/tmp/ov/layers.pkl','rb'))
def samp(g,step=0.2):
    out=[]
    for ring in ([g.exterior] if g.geom_type=="Polygon" else [p.exterior for p in g.geoms]):
        n=max(8,int(ring.length/step))
        out+= [ring.interpolate(i/n,normalized=True) for i in range(n)]
    return out
rows=[]
allm=[]
for i in range(1,len(L)-1):
    z,h,g=L[i]; gn=L[i+1][2]
    if g.area<1: continue
    pn=prep(gn); b=gn.boundary
    d=np.array([b.distance(p)*(-1 if pn.contains(p) else 1) for p in samp(g)])
    allm.append(d)
    rows.append((z,np.median(np.abs(d)),np.percentile(np.abs(d),90),np.abs(d).max(),(np.abs(d)>0.35).mean()))
A=np.concatenate(allm)
print("all moves |d| percentiles 50/90/99/99.9:",np.percentile(np.abs(A),[50,90,99,99.9]).round(3))
h=np.histogram(np.abs(A),bins=[0,.02,.05,.1,.15,.2,.3,.4,.5,.6,.7,.8,1,2,5])
for a,b,c in zip(h[1],h[1][1:],h[0]): print(f"{a:.2f}-{b:.2f} {c}")
for r in rows[::12]: print("z%.1f med %.3f p90 %.3f max %.2f frac>0.35 %.3f"%r)
