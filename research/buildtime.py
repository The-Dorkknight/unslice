# Required Notice: Copyright Matthew Armstrong (https://github.com/The-Dorkknight)
# Licensed under the PolyForm Noncommercial License 1.0.0. No warranty.
# Research script (0.2.7 step-recognition study): reads /tmp/ov/layers.pkl from the overhang test; not part of the plug-in.
import time
exec(open('buildfit.py').read().split("zmax=44.0")[0])
for step in (1.0,0.6):
  t=time.time(); zs=np.arange(Z[0],44.0+1e-6,step)
  ts=BRepOffsetAPI_ThruSections(True,False,1e-6); ts.CheckCompatibility(False)
  for z in zs:
    p=BRepBuilderAPI_MakePolygon()
    for ci in range(4): p.Add(gp_Pnt(float(sp[ci][0](z)),float(sp[ci][1](z)),float(z)))
    p.Close(); ts.AddWire(p.Wire())
  ts.Build(); s=ts.Shape(); b=time.time()-t
  from OCP.TopExp import TopExp_Explorer; from OCP.TopAbs import TopAbs_FACE
  e=TopExp_Explorer(s,TopAbs_FACE); n=0
  while e.More(): n+=1; e.Next()
  print(f"{step} mm: build {b:.2f} s, {n} faces")
