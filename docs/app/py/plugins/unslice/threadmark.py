# Required Notice: Copyright Matthew Armstrong (https://github.com/The-Dorkknight)
# Licensed under the PolyForm Noncommercial License 1.0.0. No warranty.
"""
Mark detected threads in a finished STEP (worker process; runs after the part has been written and checked).

What it adds, so a CAD program shows the thread to whoever opens the file:
  * the part keeps its solid, now named "<file> (Unslice): threads ..." ;
  * one construction body per thread, named like "Thread 1: M8 x 1.25 RH external, major 7.97, minor 6.49, pitch
    1.250, Z2.00-14.00": the major and minor circles at both ends of the threaded stretch and the axis line (curves
    only, no solid, coloured orange where the program reads STEP colours);
  * the same lines in the STEP header (FILE_DESCRIPTION), readable in any text editor.
If anything goes wrong, or the part read back is not the same solid, the original file is kept as it was.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import sys


def emit(**kw):
    print("@@" + json.dumps(kw), flush=True)


def _ascii(s):
    return s.encode("ascii", "replace").decode("ascii").replace("'", "")


def main(spec_path):
    spec = json.load(open(spec_path, encoding="utf-8"))
    path = spec["out"]
    try:
        from tostep.plugins.mesh2step import classic as core
        from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge
        from OCP.BRep import BRep_Builder
        from OCP.BRepGProp import BRepGProp
        from OCP.GProp import GProp_GProps
        from OCP.Geom import Geom_Circle
        from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt
        from OCP.IFSelect import IFSelect_RetDone
        from OCP.Interface import Interface_Static
        from OCP.Quantity import Quantity_Color, Quantity_TOC_RGB
        from OCP.STEPCAFControl import STEPCAFControl_Writer
        from OCP.STEPControl import STEPControl_AsIs
        from OCP.TCollection import TCollection_ExtendedString
        from OCP.TDataStd import TDataStd_Name
        from OCP.TDocStd import TDocStd_Document
        from OCP.TopoDS import TopoDS_Compound
        from OCP.XCAFDoc import XCAFDoc_ColorCurv, XCAFDoc_DocumentTool

        def S(cls, name):
            return getattr(cls, name + "_s", None) or getattr(cls, name)

        def volume(sh):
            g = GProp_GProps()
            S(BRepGProp, "VolumeProperties")(sh, g)
            return g.Mass()

        from OCP.Bnd import Bnd_Box
        from OCP.BRepBndLib import BRepBndLib

        def bbox(sh):
            bb = Bnd_Box()
            S(BRepBndLib, "Add")(sh, bb)
            lo, hi = bb.CornerMin(), bb.CornerMax()
            return (lo.X(), lo.Y(), lo.Z(), hi.X(), hi.Y(), hi.Z())

        part = core.read_step(path)
        v0 = volume(part)
        b0 = bbox(part)
        n0 = sum(1 for _ in core._explore(part, core.TopAbs_SOLID))
        doc = TDocStd_Document(TCollection_ExtendedString("MDTV-XCAF"))
        shapes = S(XCAFDoc_DocumentTool, "ShapeTool")(doc.Main())
        colours = S(XCAFDoc_DocumentTool, "ColorTool")(doc.Main())
        lab = shapes.AddShape(part, False)
        S(TDataStd_Name, "Set")(lab, TCollection_ExtendedString(_ascii(spec["part_name"])))
        orange = Quantity_Color(1.0, 0.55, 0.1, Quantity_TOC_RGB)
        for t in spec["threads"]:
            b = BRep_Builder()
            comp = TopoDS_Compound()
            b.MakeCompound(comp)
            cx, cy = t["centre"]
            for z in (t["z0"], t["z1"]):
                for d in (t["major"], t["minor"]):
                    circ = Geom_Circle(gp_Ax2(gp_Pnt(cx, cy, z), gp_Dir(0, 0, 1)), d / 2)
                    b.Add(comp, BRepBuilderAPI_MakeEdge(circ).Edge())
            b.Add(comp, BRepBuilderAPI_MakeEdge(gp_Pnt(cx, cy, t["z0"]), gp_Pnt(cx, cy, t["z1"])).Edge())
            tl = shapes.AddShape(comp, False)
            S(TDataStd_Name, "Set")(tl, TCollection_ExtendedString(_ascii(t["name"])))
            colours.SetColor(tl, orange, XCAFDoc_ColorCurv)
        S(Interface_Static, "SetCVal")("write.step.unit", "MM")
        S(Interface_Static, "SetCVal")("write.step.schema", "AP214IS")
        w = STEPCAFControl_Writer()
        w.SetNameMode(True)
        w.SetColorMode(True)
        w.Transfer(doc, STEPControl_AsIs)
        tmp = path + ".marking.step"
        if w.Write(tmp) != IFSelect_RetDone:
            raise IOError("the marked STEP could not be written")
        # the header: what was found, for anyone who opens the file in a text editor
        text = open(tmp, encoding="latin-1").read()
        lines = ["Rebuilt by Unslice from a sliced file; threads found (sketch circles in the file):"] + \
            [_ascii(t["name"])[:250] for t in spec["threads"]]
        desc = "FILE_DESCRIPTION((%s),'2;1');" % ",".join("'%s'" % s for s in lines)
        text = re.sub(r"FILE_DESCRIPTION\s*\(\s*\(.*?\)\s*,\s*'[^']*'\s*\)\s*;", lambda m: desc, text, count=1, flags=re.S)
        open(tmp, "w", encoding="latin-1").write(text)
        back = core.read_step(tmp)
        n1 = sum(1 for _ in core._explore(back, core.TopAbs_SOLID))
        v1 = volume(back)
        b1 = bbox(back)
        # same solid count, same box, same volume to 0.1 % (volume integration over curved faces varies by ~0.03 %)
        if (n1 != n0 or abs(v1 - v0) > 1e-3 * max(abs(v0), 1.0)
                or max(abs(x - y) for x, y in zip(b0, b1)) > 0.01):
            os.remove(tmp)
            raise ValueError("the part read back differently (%d solids, %.3f mm3; was %d, %.3f mm3)" % (n1, v1, n0, v0))
        shutil.move(tmp, path)
        emit(s="%d thread(s) marked in the STEP" % len(spec["threads"]))
        return 0
    except Exception as e:                              # never spoil the part: the unmarked file stays
        emit(e="threads not marked in the STEP: %s" % e)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
