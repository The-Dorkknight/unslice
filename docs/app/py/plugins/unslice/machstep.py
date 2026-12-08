# Required Notice: Copyright Matthew Armstrong (https://github.com/The-Dorkknight)
# Licensed under the PolyForm Noncommercial License 1.0.0. No warranty.
"""
machstep — runs in a worker process of its own (stepper.convert_machined): a flat part or a block of stock with
extrude-cuts taken out of it, as a STEP (and its STL).

    spec.json = {"base": {"wkt", "z0", "h"}, "cuts": [{"wkt", "z0", "h", "what"}], "out": "...step",
                 "stl_out": "...stl", "keep_inner": bool, "stock": [x0, y0, x1, y1], "tol": 0.02}

Every outline goes through the toolbox's own sketch fitter (lines and arcs, as slabstep does), so a hole cut by a
round tool comes out as a true cylinder. All the cuts are taken out in one boolean step. With keep_inner, solids
that touch the edge of the stock (the frame left round a part that was cut out) are dropped. The result is written
only if it reads back as a valid solid. Prints the worker's "@@" lines like slabstep.
"""
from __future__ import annotations

import json
import sys
import time


def emit(**kw):
    sys.stdout.write("@@" + json.dumps(kw) + "\n")
    sys.stdout.flush()


def main(path):
    t0 = time.time()
    with open(path, encoding="utf-8") as fh:
        spec = json.load(fh)
    log = lambda s: emit(l=str(s))  # noqa: E731
    try:
        from tostep.plugins.mesh2step import classic as core
        from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
        from OCP.BRepCheck import BRepCheck_Analyzer
        from OCP.BRepBndLib import BRepBndLib
        from OCP.Bnd import Bnd_Box
        from OCP.ShapeFix import ShapeFix_Shape
        try:
            from OCP.collections import List_TopoDS_Shape as TopTools_ListOfShape
        except ImportError:
            from OCP.TopTools import TopTools_ListOfShape
        from OCP.BRep import BRep_Builder
        from OCP.TopoDS import TopoDS_Compound
        from unslice import slabstep
        tol = float(spec.get("tol", 0.02))
        cuts = spec.get("cuts") or []
        if spec.get("slabs"):                  # height-map route: the material as stacked slabs that never overlap
            prisms = []
            for k, sl in enumerate(spec["slabs"]):
                solid, _note = slabstep.extrude(sl, tol, straight=True)
                prisms.append(solid)
                if k % 5 == 4:
                    log("Slab %d of %d built" % (k + 1, len(spec["slabs"])))
                emit(p=0.1 + 0.4 * (k + 1) / len(spec["slabs"]))
            log("Joining %d slabs" % len(prisms))
            shape = slabstep._tree_fuse(prisms)
            cuts = []
        else:
            base, note = slabstep.extrude(spec["base"], tol)
            log("Base: %s, %.2f mm thick" % (note, float(spec["base"]["h"])))
            shape = base
        emit(p=0.2)
        if cuts:
            tools = TopTools_ListOfShape()
            for k, c in enumerate(cuts):
                solid, note = slabstep.extrude(c, tol)
                tools.Append(solid)
                log("Cut %d of %d (%s): %s, from Z%.3f, %.3f mm" % (k + 1, len(cuts), c.get("what", "cut"), note,
                                                                     float(c["z0"]), float(c["h"])))
                emit(p=0.2 + 0.4 * (k + 1) / len(cuts))
            args = TopTools_ListOfShape()
            args.Append(base)
            op = BRepAlgoAPI_Cut()
            op.SetArguments(args)
            op.SetTools(tools)
            op.SetRunParallel(False)
            op.Build()
            if not op.IsDone():
                raise RuntimeError("taking the cuts out of the stock failed")
            shape = op.Shape()
        fx = ShapeFix_Shape(shape)
        fx.Perform()
        shape = fx.Shape()
        solids = list(core._explore(shape, core.TopAbs_SOLID))
        kept = solids
        if spec.get("keep_inner") and spec.get("stock") and len(solids) > 1:
            x0, y0, x1, y1 = spec["stock"]
            inner = []
            for s in solids:
                bb = Bnd_Box()
                BRepBndLib.Add_s(s, bb)
                a, b = bb.CornerMin(), bb.CornerMax()
                e = 0.05
                if a.X() > x0 + e and a.Y() > y0 + e and b.X() < x1 - e and b.Y() < y1 - e:
                    inner.append(s)
            if inner:
                log("%d piece(s) cut free of the stock kept; %d piece(s) touching the stock edge (the frame) dropped"
                    % (len(inner), len(solids) - len(inner)))
                kept = inner
        if len(kept) != len(solids) or len(kept) > 1:
            comp = TopoDS_Compound()
            bld = BRep_Builder()
            bld.MakeCompound(comp)
            for s in kept:
                bld.Add(comp, s)
            shape = comp
        emit(p=0.7)
        best = None
        for cand in (lambda: core._unify(shape, 1e-6), lambda: shape):
            try:
                c = cand()
            except Exception:  # noqa
                continue
            if BRepCheck_Analyzer(c).IsValid():
                best = c
                break
        if best is None:
            raise RuntimeError("the cut part is not a valid solid")
        core.write_step(best, spec["out"])
        back = core.read_step(spec["out"])
        n_sol = sum(1 for _ in core._explore(back, core.TopAbs_SOLID))
        if not n_sol:
            raise RuntimeError("the STEP did not read back as a solid")
        faces = core._count_faces(back)
        vol = core._volume(back)
        facts = {"solid": True, "valid": True, "route": spec.get("route", "machined"), "faces": faces,
                 "solids": n_sol, "volume": vol, "dropped": len(solids) - len(kept)}
        if spec.get("stl_out"):
            v, f = slabstep.tessellate(back, float(spec.get("defl", 0.01)))
            ok, sf = slabstep.save_stl(v, f, spec["stl_out"])
            facts["stl_ok"] = bool(ok)
            facts.update(sf)
        emit(d=facts)
        emit(p=1.0)
        emit(s="%d solid(s), %d faces, %.1f mm3, %.1f s" % (n_sol, faces, vol, time.time() - t0))
        return 0
    except Exception as e:  # noqa
        import traceback
        emit(l=traceback.format_exc().strip().splitlines()[-1])
        emit(e=str(e))
        return 1
