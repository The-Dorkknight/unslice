# Required Notice: Copyright Matthew Armstrong (https://github.com/The-Dorkknight)
# Licensed under the PolyForm Noncommercial License 1.0.0. No warranty.
# Research script (0.2.7 step-recognition study): reads /tmp/ov/layers.pkl from the overhang test; not part of the plug-in.
import time, numpy as np
exec(open('colfit.py').read().split("from shapely.geometry import Polygon")[0].replace('print(','(lambda *a,**k:None)('))
from OCP.gp import gp_Pnt
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakePolygon, BRepBuilderAPI_MakeWire
from OCP.BRepOffsetAPI import BRepOffsetAPI_ThruSections
from OCP.GProp import GProp_GProps
from OCP.BRepGProp import BRepGProp
from OCP.BRepCheck import BRepCheck_Analyzer
from OCP.BRepAlgoAPI import BRepAlgoAPI_Section
from OCP.gp import gp_Pln, gp_Dir
from OCP.BRepGProp import BRepGProp
from shapely.geometry import Polygon
sp=[[UnivariateSpline(Z,C[:,ci,ax],s=0.002*len(Z)) for ax in range(2)] for ci in range(4)]
zmax=44.0
for step in (2.0,1.0):
  t=time.time()
  zs=np.arange(Z[0],zmax+1e-6,step)
  ts=BRepOffsetAPI_ThruSections(True,False,1e-6); ts.CheckCompatibility(False)
  for z in zs:
    p=BRepBuilderAPI_MakePolygon()
    for ci in range(4): p.Add(gp_Pnt(float(sp[ci][0](z)),float(sp[ci][1](z)),float(z)))
    p.Close(); ts.AddWire(p.Wire())
  ts.Build(); s=ts.Shape()
  g=GProp_GProps(); BRepGProp.VolumeProperties_s(s,g)
  ok=BRepCheck_Analyzer(s).IsValid()
  # expected: area of fitted rects integrated
  exp=np.trapezoid([Polygon([(sp[c][0](z),sp[c][1](z)) for c in range(4)]).area for z in np.linspace(zs[0],zs[-1],400)],np.linspace(zs[0],zs[-1],400))
  # deviation: compare section at every printed layer mid-height to fitted rect
  worst=0
  for z,h,gg in L:
    zm=z-h/2
    if not (zs[0]<zm<zs[-1]): continue
    sec=BRepAlgoAPI_Section(s,gp_Pln(gp_Pnt(0,0,zm),gp_Dir(0,0,1))); sec.Build()
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopAbs import TopAbs_VERTEX
    from OCP.BRep import BRep_Tool
    from OCP.TopoDS import TopoDS
    e=TopExp_Explorer(sec.Shape(),TopAbs_VERTEX); pts=[]
    while e.More():
        v=BRep_Tool.Pnt_s(TopoDS.Vertex(e.Current())); pts.append((v.X(),v.Y())); e.Next()
    R=Polygon([(sp[c][0](zm),sp[c][1](zm)) for c in range(4)])
    worst=max([worst]+[R.exterior.distance(__import__('shapely').geometry.Point(p)) for p in pts])
  print(f"sections every {step} mm: {len(zs)} sections, valid {ok}, volume {g.Mass():.1f} vs fitted {exp:.1f} ({100*(g.Mass()/exp-1):+.2f}%), worst corner off fit {worst:.3f} mm, {time.time()-t:.1f} s")
