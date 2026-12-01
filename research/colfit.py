# Required Notice: Copyright Matthew Armstrong (https://github.com/The-Dorkknight)
# Licensed under the PolyForm Noncommercial License 1.0.0. No warranty.
# Research script (0.2.7 step-recognition study): reads /tmp/ov/layers.pkl from the overhang test; not part of the plug-in.
import pickle, sys, numpy as np
sys.path.insert(0,'/home/claude/unslice/plugins')
from unslice import slabs
from scipy.interpolate import UnivariateSpline
L=pickle.load(open('/tmp/ov/layers.pkl','rb'))
Z=[];C=[];kinds=[]
for z,h,g in L:
    if z<2.2 or z>48.2: continue
    c=slabs._carrier(g)
    xy=np.array(c.exterior.coords[:-1])
    kinds.append(len(xy))
    if len(xy)!=4: continue
    # order corners: start at min x+y, ccw
    k=np.argmin(xy.sum(1)); xy=np.roll(xy,-k,0)
    Z.append(z-h/2); C.append(xy)
print("carrier corner counts:",{k:kinds.count(k) for k in set(kinds)})
Z=np.array(Z);C=np.array(C)
for ci in range(4):
  for ax in range(2):
    y=C[:,ci,ax]
    for s in (0.0005,0.002,0.01):
      sp=UnivariateSpline(Z,y,s=s*len(Z)); r=y-sp(Z)
      if s==0.002: print(f"corner{ci} {'xy'[ax]}: knots {len(sp.get_knots())}, resid rms {np.sqrt((r**2).mean()):.3f} max {np.abs(r).max():.3f}  (s={s})")
from shapely.geometry import Polygon
fit=np.zeros_like(C)
for ci in range(4):
  for ax in range(2):
    fit[:,ci,ax]=UnivariateSpline(Z,C[:,ci,ax],s=0.002*len(Z))(Z)
idx=[i for i,(z,h,g) in enumerate(L) if 2.2<=z<=48.2 and len(slabs._carrier(g).exterior.coords)==5]
deps=[];over=[];stat=[]
for k,i in enumerate(idx):
    z,h,g=L[i]; R=Polygon(fit[k])
    notch=R.difference(g); extra=g.difference(R)
    over.append(extra.area)
    parts=[p for p in getattr(notch,'geoms',[notch]) if p.area>0.02]
    for p in parts:
        d=max(R.exterior.distance(__import__('shapely').geometry.Point(c)) for c in p.exterior.coords)
        deps.append(d)
    stat.append((z,len(parts),notch.area,extra.area))
deps=np.array(deps)
print("notch pieces",len(deps),"depth pct 10/50/90/max",np.percentile(deps,[10,50,90,100]).round(2))
h=np.histogram(deps,bins=[0,.1,.2,.3,.4,.5,.6,.7,.8,1,1.5,3]); print(list(zip(h[1].round(2),h[0])))
print("material outside fitted carrier mm2/layer: mean %.4f max %.3f"%(np.mean(over),np.max(over)))
for s in stat[::15]: print("z%.1f notches %d area %.2f outside %.3f"%s)
