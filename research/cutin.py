# Required Notice: Copyright Matthew Armstrong (https://github.com/The-Dorkknight)
# Licensed under the PolyForm Noncommercial License 1.0.0. No warranty.
# Research script (0.2.7 step-recognition study): reads /tmp/ov/layers.pkl from the overhang test; not part of the plug-in.
import time
exec(open('buildfit.py').read().split("zmax=44.0")[0])
from shapely.geometry import Point
from shapely.ops import unary_union
from OCP.BRepPrimAPI import BRepPrimAPI_MakePrism
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace
from OCP.gp import gp_Vec
from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
from OCP.TopoDS import TopoDS_Compound
from OCP.BRep import BRep_Builder
from OCP.TopExp import TopExp_Explorer; from OCP.TopAbs import TopAbs_FACE
z0,z1=Z[0],44.0
zs=np.arange(z0,z1+1e-6,1.0)
ts=BRepOffsetAPI_ThruSections(True,False,1e-6); ts.CheckCompatibility(False)
for z in zs:
    p=BRepBuilderAPI_MakePolygon()
    for ci in range(4): p.Add(gp_Pnt(float(sp[ci][0](z)),float(sp[ci][1](z)),float(z)))
    p.Close(); ts.AddWire(p.Wire())
ts.Build(); base=ts.Shape()
def face(poly,z):
    w=BRepBuilderAPI_MakePolygon()
    for x,y in list(poly.exterior.coords)[:-1]: w.Add(gp_Pnt(x,y,z))
    w.Close(); f=BRepBuilderAPI_MakeFace(w.Wire())
    for hole in poly.interiors:
        hw=BRepBuilderAPI_MakePolygon()
        for x,y in list(hole.coords)[:-1]: hw.Add(gp_Pnt(x,y,z))
        hw.Close(); f.Add(hw.Wire())
    return f.Face()
tools=[];n=0;t=time.time()
for z,h,g in L:
    zb=z-h; zm=z-h/2
    if zb<z0+0.01 or z>z1-0.01: continue
    R=Polygon([(sp[c][0](zm),sp[c][1](zm)) for c in range(4)])
    notch=R.buffer(0.3,join_style=2).difference(g)       # reach out past the face so the cut opens cleanly
    keep=[]
    for p in getattr(notch,'geoms',[notch]):
        core=p.intersection(R)
        if core.area<0.02: continue
        d=max(R.exterior.distance(Point(c)) for c in core.exterior.coords) if core.geom_type=="Polygon" else 0
        if d>0.3: keep.append(p.simplify(0.03))
    for p in keep:
        if p.geom_type!="Polygon": continue
        tools.append(BRepPrimAPI_MakePrism(face(p,zb),gp_Vec(0,0,h)).Shape()); n+=1
print("notch prisms",n, "prep %.1f s"%(time.time()-t))
t=time.time()
B=BRep_Builder(); comp=TopoDS_Compound(); B.MakeCompound(comp)
for s in tools: B.Add(comp,s)
out=BRepAlgoAPI_Cut(base,comp).Shape()
e=TopExp_Explorer(out,TopAbs_FACE); nf=0
while e.More(): nf+=1; e.Next()
g1=GProp_GProps(); BRepGProp.VolumeProperties_s(out,g1); g0=GProp_GProps(); BRepGProp.VolumeProperties_s(base,g0)
printed=sum(gg.area*h for z,h,gg in L if z0+0.01<=z-h and z<=z1-0.01)
print("cut %.1f s, valid %s, faces %d, volume %.1f (base %.1f, printed layers in range ~%.1f)"%(time.time()-t,BRepCheck_Analyzer(out).IsValid(),nf,g1.Mass(),g0.Mass(),printed))
from OCP.STEPControl import STEPControl_Writer, STEPControl_AsIs
w=STEPControl_Writer(); w.Transfer(out,STEPControl_AsIs); w.Write('/tmp/ov/recog.step')
