# Required Notice: Copyright Matthew Armstrong (https://github.com/The-Dorkknight)
# Licensed under the PolyForm Noncommercial License 1.0.0. No warranty.
"""
slabstep — runs in a worker process of its own (see stepper.py): builds the STEP from slabs.

    spec.json = {"slabs": [{"z0", "h", "wkt"}], "out": "...step", "mesh": "...stl", "tol": 0.02, "max_dev": 0.3}

Each slab's outline is fitted with lines and arcs by the toolbox's own sketch fitter (mesh2step.profile2d,
the code behind Extrude outline's "smooth sketch"), extruded, and the slabs are fused into one solid.
Faces that continue from one slab to the next (a wall straight up the whole part) are merged again. The
result is accepted only if it is a valid closed solid and stays within `max_dev` of the rebuilt mesh.
Prints the toolbox worker's "@@" lines: {"l": log} {"p": progress} {"s": summary} {"e": error}.
"""
from __future__ import annotations

import json
import math
import os
import sys
import time


def emit(**kw):
    sys.stdout.write("@@" + json.dumps(kw) + "\n")
    sys.stdout.flush()


def extrude(s, tol, straight=False):
    from shapely import wkt
    from tostep.plugins.mesh2step import classic as core
    from tostep.plugins.mesh2step import profile2d
    from OCP.BRepCheck import BRepCheck_Analyzer
    from OCP.ShapeFix import ShapeFix_Shape
    outlines = profile2d.outlines_from(wkt.loads(s["wkt"]), 0.0, min_area=1e-4)
    notes = []
    try:
        if straight:
            raise ValueError("straight segments asked for")
        solid = profile2d.extrude(outlines, "z", float(s["z0"]), float(s["h"]), tol, dense=outlines, smooth=True,
                                  notes=notes)
        fx = ShapeFix_Shape(solid)
        fx.Perform()
        if not BRepCheck_Analyzer(fx.Shape()).IsValid():
            raise ValueError("smooth sketch invalid")
        solid = fx.Shape()
        area = wkt.loads(s["wkt"]).area        # arcs and splines round off sharp corners (embossed text, a slot):
        if area > 0 and abs(core._volume(solid) / float(s["h"]) - area) > 0.003 * area:
            raise ValueError("the fitted outline is not the traced one")
    except Exception:  # noqa  (straight segments always work)
        solid = profile2d.extrude(outlines, "z", float(s["z0"]), float(s["h"]), tol)
        fx = ShapeFix_Shape(solid)              # without this the holes of some outlines come out inside-out
        fx.Perform()
        solid = fx.Shape()
        notes = ["kept as straight segments"]
    arcs = sum(1 for n in notes if "arc" in n or "circle" in n)
    return solid, "%d island(s), %d hole(s)%s" % (len(outlines), sum(len(o.holes) for o in outlines),
                                                  ", %d loop(s) fitted with arcs" % arcs if arcs else "")


def _loop_wire(pts, z, tol, n=64):
    """A closed wire for one loop at height z: a true circle when it is round, else a smooth periodic spline
    through n points spaced evenly along it, starting at the same angle on every section (so a loft does not twist)."""
    import numpy as np
    from tostep.plugins.mesh2step import profile2d
    from OCP.gp import gp_Ax2, gp_Circ, gp_Dir, gp_Pnt
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge, BRepBuilderAPI_MakeWire
    from OCP.GeomAPI import GeomAPI_Interpolate
    try:                                       # the name differs between OCP builds
        from OCP.collections import HArray1_gp_Pnt as TColgp_HArray1OfPnt
    except ImportError:
        from OCP.TColgp import TColgp_HArray1OfPnt
    pts = np.asarray(pts, float)
    if np.allclose(pts[0], pts[-1]):
        pts = pts[:-1]
    rf = profile2d._round_fit(pts, tol)
    if rf is not None:
        c, r = rf
        circ = gp_Circ(gp_Ax2(gp_Pnt(float(c[0]), float(c[1]), z), gp_Dir(0, 0, 1)), float(r))
        return BRepBuilderAPI_MakeWire(BRepBuilderAPI_MakeEdge(circ).Edge()).Wire()
    a2 = 0.5 * np.sum(pts[:, 0] * np.roll(pts[:, 1], -1) - np.roll(pts[:, 0], -1) * pts[:, 1])
    if a2 < 0:
        pts = pts[::-1]
    c = pts.mean(0)
    start = int(np.argmax(pts[:, 0] - c[0] - np.abs(pts[:, 1] - c[1])))       # the point furthest along +X
    pts = np.roll(pts, -start, axis=0)
    closed = np.vstack([pts, pts[:1]])
    seg = np.hypot(*np.diff(closed, axis=0).T)
    cum = np.concatenate([[0], np.cumsum(seg)])
    t = np.linspace(0, cum[-1], n, endpoint=False)
    xs, ys = np.interp(t, cum, closed[:, 0]), np.interp(t, cum, closed[:, 1])
    arr = TColgp_HArray1OfPnt(1, n)
    for i in range(n):
        arr.SetValue(i + 1, gp_Pnt(float(xs[i]), float(ys[i]), z))
    it = GeomAPI_Interpolate(arr, True, 1e-6)
    it.Perform()
    return BRepBuilderAPI_MakeWire(BRepBuilderAPI_MakeEdge(it.Curve()).Edge()).Wire()


def loft(sections, tol, ruled=True):
    """Loft through the outer loops; holes (the same number on every section) lofted too and cut away."""
    from shapely import wkt
    from OCP.BRepOffsetAPI import BRepOffsetAPI_ThruSections
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
    geoms = []
    for s in sections:
        g = wkt.loads(s["wkt"])
        if g.geom_type != "Polygon":
            g = max(g.geoms, key=lambda q: q.area)
        geoms.append((float(s["z"]), g))

    def thru(loops):
        ts = BRepOffsetAPI_ThruSections(True, ruled, 1e-6)   # smooth first, ruled if the smooth skin wanders
        for z, pts in loops:
            ts.AddWire(_loop_wire(pts, z, tol))
        ts.CheckCompatibility(True)        # matches the wires up, else the skin twists and loses up to 40% of the volume
        ts.Build()
        if not ts.IsDone():
            raise RuntimeError("the loft through %d sections failed" % len(loops))
        return ts.Shape()
    if sections and sections[0].get("pts") is not None:     # step recognition: matched points, built as given
        return _fitted_loft(sections, ruled)
    solid = thru([(z, list(g.exterior.coords)) for z, g in geoms])
    nh = {len(g.interiors) for _, g in geoms}
    if len(nh) == 1 and nh != {0}:
        for k in range(nh.pop()):
            loops = []
            for z, g in geoms:
                hs = sorted(g.interiors, key=lambda r: -abs(__import__("shapely").geometry.Polygon(r).area))
                loops.append((z, list(hs[k].coords)))
            cut = BRepAlgoAPI_Cut(solid, thru(loops))
            if cut.IsDone():
                solid = cut.Shape()
    return solid


def _fitted_loft(sections, ruled):
    """Step recognition: sections whose points already correspond (corner k above corner k), so no matching is
    needed. A cornered carrier is a polygon (straight sides, sharp corners: one face per side); a round one is a
    closed spline through its points."""
    from OCP.gp import gp_Pnt
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakePolygon, BRepBuilderAPI_MakeEdge, BRepBuilderAPI_MakeWire
    from OCP.BRepOffsetAPI import BRepOffsetAPI_ThruSections
    from OCP.GeomAPI import GeomAPI_Interpolate
    try:
        from OCP.collections import HArray1_gp_Pnt as TColgp_HArray1OfPnt
    except ImportError:
        from OCP.TColgp import TColgp_HArray1OfPnt
    ts = BRepOffsetAPI_ThruSections(True, ruled, 1e-6)
    for s in sections:
        z, pts = float(s["z"]), s["pts"]
        if len(pts) <= 12:
            pg = BRepBuilderAPI_MakePolygon()
            for x, y in pts:
                pg.Add(gp_Pnt(float(x), float(y), z))
            pg.Close()
            ts.AddWire(pg.Wire())
        else:
            arr = TColgp_HArray1OfPnt(1, len(pts))
            for k, (x, y) in enumerate(pts):
                arr.SetValue(k + 1, gp_Pnt(float(x), float(y), z))
            it = GeomAPI_Interpolate(arr, True, 1e-6)
            it.Perform()
            ts.AddWire(BRepBuilderAPI_MakeWire(BRepBuilderAPI_MakeEdge(it.Curve()).Edge()).Wire())
    ts.CheckCompatibility(False)
    ts.Build()
    if not ts.IsDone():
        raise RuntimeError("the fitted loft through %d sections failed" % len(sections))
    return ts.Shape()


def stl_out_wanted(spec):
    return bool(spec.get("stl_out"))


def _loft_fits(solid, piece, max_dev):
    """True when the lofted skin really follows the outlines it was built through. A skin through traced outlines can
    wander, and a loft that wanders both misses the printed shape and spoils the next join."""
    import trimesh
    try:
        v, f = tessellate(solid, 0.01)
        return section_check(trimesh.Trimesh(v, f, process=False), piece.get("layers") or [piece])[1] <= max_dev
    except Exception:  # noqa
        return False


def _tool(t, way=None):
    """One engraving cut (engrave.py): the numeral's outline on its tangent plane, a little outside the surface,
    extruded inwards past its depth."""
    import numpy as np
    from shapely import wkt
    from OCP.gp import gp_Pnt, gp_Vec
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakePolygon, BRepBuilderAPI_MakeFace
    from OCP.BRepPrimAPI import BRepPrimAPI_MakePrism
    if (way or t["ways"][0]).get("bands"):        # step recognition: tangent-plane bands, fused into one tool
        return _tree_fuse([_tool(dict(b, ways=[{"d": b["n"], "depth": b["dn"]}])) for b in (way or t["ways"][0])["bands"]])
    if (way or t["ways"][0]).get("steps"):        # step recognition: the feature as printed, one prism per layer
        from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace as _MF, BRepBuilderAPI_MakePolygon as _MP

        def face(poly, z):
            def ring(coords):
                pg = _MP()
                for x, y in list(coords)[:-1]:
                    pg.Add(gp_Pnt(float(x), float(y), z))
                pg.Close()
                return pg.Wire()
            mf = _MF(ring(poly.exterior.coords), True)
            for h in poly.interiors:
                mf.Add(ring(h.coords))
            return mf.Face()
        prisms = [BRepPrimAPI_MakePrism(face(wkt.loads(q["tool"]), float(q["z0"])), gp_Vec(0, 0, float(q["h"]))).Shape()
                  for q in t.get("prisms") or t["slices"]]
        return _tree_fuse(prisms)
    o, u, v, n = (np.array(t[k], float) for k in ("o", "u", "v", "n"))
    way = way or t["ways"][0]
    d = np.array(way["d"], float)                 # the direction the text was cut in
    margin = 0.3

    def ring(coords):
        pg = BRepBuilderAPI_MakePolygon()
        for x, y in list(coords)[:-1]:
            pg.Add(gp_Pnt(*(o + u * x + v * y + d * margin)))
        pg.Close()
        return pg.Wire()
    g = wkt.loads(t["wkt"])
    mf = BRepBuilderAPI_MakeFace(ring(g.exterior.coords), True)
    for h in g.interiors:
        mf.Add(ring(h.coords))
    return BRepPrimAPI_MakePrism(mf.Face(), gp_Vec(*(-d * (float(way["depth"]) + margin)))).Shape()


def _tree_fuse(solids):
    """Fuse neighbours in pairs, then pairs of pairs: each fuse stays small, where adding one prism at a time to a
    growing solid makes every step slower (235 stacked layers: 64 s instead of 136 s)."""
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Fuse
    while len(solids) > 1:
        nxt = []
        for k in range(0, len(solids) - 1, 2):
            fu = BRepAlgoAPI_Fuse(solids[k], solids[k + 1])
            if not fu.IsDone():
                raise RuntimeError("joining stacked layers failed")
            nxt.append(fu.Shape())
        if len(solids) % 2:
            nxt.append(solids[-1])
        solids = nxt
    return solids[0]


def sections_as_slabs(piece):
    """A loft that could not be trusted, as prisms. With the layers known, every layer is stacked (neighbours with the
    same outline merged), so engraving and text between the loft's sections come back as printed. Without them each
    section is given the height from halfway below it to halfway above, so the stack holds the loft's volume."""
    lay = piece.get("printed") or piece.get("layers")      # a fitted run falls back to its layers as printed
    if lay:
        from shapely import wkt
        out = []
        for q in lay:
            g = wkt.loads(q["wkt"])
            if out and abs(out[-1]["z0"] + out[-1]["h"] - q["z0"]) < 1e-6:
                prev = out[-1]["_g"]
                if prev.symmetric_difference(g).area / max(prev.length, 1e-6) < 0.01:
                    out[-1]["h"] += q["h"]
                    continue
            out.append({"kind": "extrude", "z0": q["z0"], "h": q["h"], "wkt": q["wkt"], "_g": g})
        for o in out:
            o.pop("_g")
        return out
    zs = [float(q["z"]) for q in piece["sections"]]
    edges = [zs[0]] + [(a + b) / 2 for a, b in zip(zs, zs[1:])] + [zs[-1]]
    out = []
    for k, q in enumerate(piece["sections"]):
        if edges[k + 1] - edges[k] > 1e-9:
            out.append({"kind": "extrude", "z0": edges[k], "h": edges[k + 1] - edges[k], "wkt": q["wkt"]})
    return out


def expected_volume(s):
    """What the plan says a piece holds: area x height; a loft: the trapezoid rule over its sections."""
    from shapely import wkt
    if s.get("kind") == "loft" and s.get("layers"):
        return sum(wkt.loads(q["wkt"]).area * float(q["h"]) for q in s["layers"])
    if s.get("kind") == "loft":
        secs = [(float(q["z"]), wkt.loads(q["wkt"]).area) for q in s["sections"]]
        return sum((b[0] - a[0]) * (a[1] + b[1]) / 2 for a, b in zip(secs, secs[1:]))
    return wkt.loads(s["wkt"]).area * float(s["h"])


def section_check(tm, slabs):
    """Cut the tessellated STEP at the middle of every extruded piece (and inside both ends and the middle of every
    loft section) and compare with the outline the plan has there. Returns (mean, worst) distance in mm."""
    import numpy as np
    from shapely import wkt
    from shapely.geometry import Polygon
    cuts = []
    for s in slabs:
        if s.get("kind") == "loft" and s.get("layers"):
            cuts.extend((float(q["z0"]) + float(q["h"]) / 2, wkt.loads(q["wkt"])) for q in s["layers"])
            continue
        if s.get("kind") == "loft":
            zs = [float(q["z"]) for q in s["sections"]]
            span = zs[-1] - zs[0]
            for k, q in enumerate(s["sections"]):
                nudge = min(0.02 * span, 0.02)           # just inside the end faces: a bigger step measures the slope, not the fit
                z = zs[k] + (nudge if k == 0 else -nudge if k == len(zs) - 1 else 0.0)
                cuts.append((z, wkt.loads(q["wkt"])))
        else:
            cuts.append((float(s["z0"]) + float(s["h"]) / 2, wkt.loads(s["wkt"])))
    ds = []
    section_check.worst = (0.0, 0.0)
    for z, want in cuts:
        sec = tm.section(plane_origin=[0, 0, z], plane_normal=[0, 0, 1])
        if sec is None:
            return 0.0, 99.0
        got = None
        for d in sec.discrete:
            pg = Polygon(d[:, :2]).buffer(0)
            got = pg if got is None else got.symmetric_difference(pg)
        if got is None or got.is_empty:
            return 0.0, 99.0
        if want.geom_type != "Polygon" or got.geom_type != "Polygon":
            diff = want.symmetric_difference(got).area / max(want.length, 1e-6)
            ds.append((diff, diff * 2))
        else:
            ds.append((want.symmetric_difference(got).area / max(want.length, 1e-6), want.hausdorff_distance(got)))
        if ds[-1][1] > section_check.worst[0]:
            section_check.worst = (ds[-1][1], z)
    return float(np.mean([a for a, _ in ds])), float(max(b for _, b in ds))


def tessellate(shape, defl=0.01):
    """Triangles of a solid with every face turned the right way round (a reversed face's triangles are flipped):
    (vertices, faces), vertices not yet joined. The toolbox's own mesher is used (it cannot run on without end)."""
    import numpy as np
    from tostep.plugins.mesh2step import classic as core
    from OCP.BRep import BRep_Tool
    from OCP.TopLoc import TopLoc_Location
    core.mesh_shape(shape, defl, 0.2)
    P, T, base = [], [], 0
    for fc in core._explore(shape, core.TopAbs_FACE):
        face = core._cast("Face", fc)
        loc = TopLoc_Location()
        tri = core._S(BRep_Tool, "Triangulation")(face, loc)
        if tri is None or tri.NbTriangles() == 0:
            continue
        tr = loc.Transformation()
        V = np.array([[q.X(), q.Y(), q.Z()] for q in (tri.Node(i).Transformed(tr) for i in range(1, tri.NbNodes() + 1))])
        F = np.array([tri.Triangle(i).Get() for i in range(1, tri.NbTriangles() + 1)]) - 1
        if face.Orientation().name.endswith("REVERSED"):
            F = F[:, ::-1]
        P.append(V)
        T.append(F + base)
        base += len(V)
    return np.vstack(P), np.vstack(T)


def save_stl(v, f, path):
    """The tessellated STEP as an STL, if it is closed the way an STL is read back. (ok, facts)"""
    import numpy as np
    from unslice import meshio
    v = np.asarray(v, float)
    f = np.asarray(f, np.int64)
    if not meshio.closed_check(v, f):
        return False, {}
    meshio.write_stl(path, v, f)
    lo, hi = v.min(0), v.max(0)
    return True, {"stl_tris": int(len(f)), "stl_volume": abs(meshio.signed_volume(v, f)),
                  "stl_size": [float(x) for x in (hi - lo)]}


def main(path):
    t0 = time.time()
    with open(path, encoding="utf-8") as fh:
        spec = json.load(fh)
    log = lambda s: emit(l=str(s))  # noqa: E731
    try:
        import trimesh
        from tostep.plugins.mesh2step import classic as core
        from OCP.BRepAlgoAPI import BRepAlgoAPI_Fuse
        from OCP.BRepCheck import BRepCheck_Analyzer
        from OCP.ShapeFix import ShapeFix_Shape
        tol = float(spec.get("tol", 0.02))
        slabs = spec["slabs"]
        straight = bool(spec.get("straight"))
        from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
        from shapely import wkt as _wkt
        from shapely.geometry import Polygon as _Poly
        from shapely.ops import unary_union as _union
        tools, carved = list(spec.get("cuts") or []), set()
        for s in slabs:                           # step recognition: features travel with their fitted run
            tools.extend(s.get("features") or [])
        if any(s.get("fit") for s in slabs) and not spec.get("check_layers"):
            chk = []                              # judge the part against the printed layers (features as printed)
            for s in slabs:
                if s.get("fit"):
                    chk.extend(s["printed"])
                elif s.get("kind") == "loft" and s.get("layers"):
                    chk.extend(s["layers"])
                elif s.get("kind") == "loft":
                    chk.extend(sections_as_slabs(s))
                else:
                    chk.append(s)
            spec["check_layers"] = chk
        key = lambda z: round(float(z), 3)  # noqa: E731
        ref = {}                                  # what each layer should be now: printed, plus engraving not yet cut
        for q in spec.get("check_layers") or []:
            ref[key(q["z0"])] = [q, _wkt.loads(q["wkt"])]
        for t in tools:
            for q in t["slices"]:
                k = key(q["z0"])
                if k in ref:
                    ref[k][1] = ref[k][1].union(_wkt.loads(q["wkt"]).buffer(0.005))

        def fits(r, t, zlo, zhi):
            """Does the piece match the printed layers round this cut (inside the piece's own height)?"""
            win = _union([_wkt.loads(q["wkt"]) for q in t["slices"]]).buffer(1.5)
            v, f = tessellate(r, 0.01)
            tm = trimesh.Trimesh(v, f, process=False)
            for k, (q, want) in ref.items():
                z = float(q["z0"]) + float(q["h"]) / 2
                if not (zlo < z < zhi and t["z0"] - 0.6 < z < t["z1"] + 0.6):   # a cut across a slope reaches past its layers
                    continue
                sec = tm.section(plane_origin=[0, 0, z], plane_normal=[0, 0, 1])
                if sec is None:
                    if os.environ.get("UNSLICE_DEBUG_CUTS"):
                        log("   no section at Z%.2f" % z)
                    return False
                got = None
                for d in sec.discrete:
                    pg = _Poly(d[:, :2]).buffer(0)
                    got = pg if got is None else got.symmetric_difference(pg)
                own = _union([_wkt.loads(s2["wkt"]) for s2 in t["slices"] if key(s2["z0"]) == k] or [_Poly()])
                w = want.difference(own.buffer(0.005)).intersection(win)
                g = got.intersection(win)
                if not w.is_empty and not g.is_empty and w.hausdorff_distance(g) > float(spec.get("max_dev", 0.3)):
                    if os.environ.get("UNSLICE_DEBUG_CUTS"):
                        log("   off by %.3f at Z%.2f" % (w.hausdorff_distance(g), z))
                    return False
            return True

        def carve(solid, zlo, zhi, printed=False):
            """Cut back the engraving that reaches into this piece before it joins the stack (about 2 s a cut against
            one piece, ten times that against the whole part). Each cut is tried in the ways engrave.py offers and
            kept only if the piece then matches the printed layers round it; otherwise that numeral stays filled."""
            n0 = sum(1 for _ in core._explore(solid, core.TopAbs_SOLID))
            for k, t in enumerate(tools):
                if k in carved or t["z1"] < zlo or t["z0"] > zhi:
                    continue
                if t.get("kind") == "steps" and (t["z0"] < zlo - 1e-6 or t["z1"] > zhi + 1e-6):
                    continue                              # a feature belongs to the fitted run it lies in
                if printed and t.get("kind") == "steps":    # stacked as printed: the feature is already there
                    carved.add(k)
                    for q in t["slices"]:
                        kk = key(q["z0"])
                        if kk in ref:
                            ref[kk][1] = ref[kk][1].difference(_wkt.loads(q["wkt"]).buffer(0.005))
                    continue
                for wi, way in enumerate(t["ways"]):
                    try:
                        tc = time.time()
                        r = BRepAlgoAPI_Cut(solid, _tool(t, way)).Shape()
                        if os.environ.get("UNSLICE_DEBUG_CUTS"):
                            log("cut %d way %d: %.1f s (piece Z%.1f-%.1f, %d faces)" % (
                                k, wi, time.time() - tc, zlo, zhi, core._count_faces(solid)))
                        if os.environ.get("UNSLICE_DEBUG_CUTS"):
                            log("   valid %s, solids %d" % (BRepCheck_Analyzer(r).IsValid(), sum(1 for _ in core._explore(r, core.TopAbs_SOLID))))
                        if not (BRepCheck_Analyzer(r).IsValid()
                                and sum(1 for _ in core._explore(r, core.TopAbs_SOLID)) == n0):
                            continue
                        tf = time.time()
                        ok = fits(r, t, zlo, zhi)
                        if os.environ.get("UNSLICE_DEBUG_CUTS"):
                            log("   check %.1f s -> %s" % (time.time() - tf, ok))
                        if ok:
                            solid = r
                            carved.add(k)
                            for q in t["slices"]:
                                kk = key(q["z0"])
                                if kk in ref:
                                    ref[kk][1] = ref[kk][1].difference(_wkt.loads(q["wkt"]).buffer(0.005))
                            break
                    except Exception:  # noqa
                        pass
            return solid
        shape, want, used = None, 0.0, []

        def join(solid, where, soft=False):
            """Fuse one piece onto the stack. Checked every time: a bad join swallows what is already there, so the
            volume must keep up. False (soft) means the caller should try another way of building that piece."""
            nonlocal shape, want
            v = core._volume(solid)
            if shape is None:
                shape, want = solid, want + v
                return True
            fu = BRepAlgoAPI_Fuse(shape, solid)
            got = core._volume(fu.Shape()) if fu.IsDone() else 0.0
            if not fu.IsDone() or abs(got - (want + v)) > 0.02 * (want + v):   # too much is as bad as too little:
                #                             a skin that crosses itself measures wrong and wrecks the next join
                if soft:
                    return False
                raise RuntimeError("joining %s went wrong (%.0f mm3 instead of %.0f)" % (where, got, want + v))
            shape, want = fu.Shape(), want + v
            if os.environ.get("UNSLICE_DEBUG_CUTS"):
                log("debug: after joining %s the stack is %s" % (where, "valid" if BRepCheck_Analyzer(shape).IsValid() else "INVALID"))
            return True

        tries, marks, i = {}, [], 0             # tries[i]: ways of building loft i used up; marks: lofts kept, newest last
        WAYS = (False, True)                    # a smooth skin, then a ruled one; after that the sections are stacked
        if spec.get("ruled_first"):             # filled engraving: clean outlines, and ruled faces cut far faster
            WAYS = (True, False)
        while i < len(slabs):                   # a while loop: a loft that turns out badly is undone and redone
            s = slabs[i]
            if s.get("kind") == "loft":
                z0, z1 = float(s["sections"][0]["z"]), float(s["sections"][-1]["z"])
                snap = (shape, want, len(used))
                built = False
                while tries.get(i, 0) < len(WAYS) and not built:
                    ruled = WAYS[tries.get(i, 0)]
                    try:
                        tl = time.time()
                        skin = loft(s["sections"], tol, ruled)
                        if os.environ.get("UNSLICE_DEBUG_CUTS"):
                            log("debug: loft built in %.1f s" % (time.time() - tl))
                            tl = time.time()
                            ok_fit = _loft_fits(skin, s, float(spec.get("loft_dev") or spec.get("max_dev", 0.3)))
                            log("debug: loft checked in %.1f s (%s)" % (time.time() - tl, ok_fit))
                        built = _loft_fits(skin, s, float(spec.get("loft_dev") or spec.get("max_dev", 0.3))) \
                            and join(carve(skin, z0, z1), "the loft at Z%.2f" % z0, soft=True)
                    except Exception:  # noqa
                        built = False
                    if built:
                        used.append(s)
                        marks.append((i, snap))  # where to go back to if the loft spoils a later join
                        log("Piece %d/%d: loft from Z%.2f to Z%.2f through %d sections (%s)" % (
                            i + 1, len(slabs), z0, z1, len(s["sections"]), "ruled" if ruled else "smooth"))
                    else:
                        shape, want = snap[0], snap[1]
                        tries[i] = tries.get(i, 0) + 1
                if not built:
                    rungs = sections_as_slabs(s)
                    log("  (%.0f s in so far)" % (time.time() - t0))
                    log("Piece %d/%d: the loft from Z%.2f to Z%.2f is stacked as %d slabs instead" % (
                        i + 1, len(slabs), z0, z1, len(rungs)))
                    budget = spec.get("stack_budget_s")
                    prisms = [extrude(q, tol, straight)[0] for q in rungs]
                    nf = sum(core._count_faces(x) for x in prisms)
                    if budget and nf > int(spec.get("stack_face_limit") or 12000):
                        # an organic part (every layer a different detailed outline): the stack would be a stepped
                        # STEP of tens of thousands of faces that takes ages to join, check and save, and that no CAD
                        # program enjoys. Stop here; the mesh route gives the STL in seconds.
                        raise RuntimeError(
                            "stacking the %d layers from Z%.2f to Z%.2f would make about %d faces (organic shape?); "
                            "the layers route stops here" % (len(rungs), z0, z1, nf))
                    if budget and len(prisms) > 40:
                        # join the first 20, time it, project (joining slows as the stack grows: n log n), stop early
                        # if it will not do. Measured on this computer, so a slow PC gives up sooner, not later.
                        ts = time.time()
                        first = _tree_fuse(prisms[:20])
                        n20 = len(prisms) / 20.0
                        est = (time.time() - ts) * n20 * max(1.0, math.log2(n20)) * 1.5
                        log("  joined the first 20 of %d slices in %.1f s: about %d s for the lot" % (
                            len(prisms), time.time() - ts, est))
                        if est > float(budget):
                            raise RuntimeError(
                                "stacking the %d layers from Z%.2f to Z%.2f would take about %d min on this computer "
                                "(organic shape?); the layers route stops here" % (len(rungs), z0, z1,
                                                                                  max(1, round(est / 60))))
                        prisms = [first] + prisms[20:]
                    block = carve(_tree_fuse(prisms), z0, z1, printed=True)
                    if not join(block, "the stacked layers from Z%.2f" % z0, soft=bool(marks)):
                        j, (shape, want, n) = marks.pop()       # an older loft is what went wrong
                        del used[n:]
                        tries[j] = tries.get(j, 0) + 1
                        i = j
                        log("The loft below Z%.2f did not sit right; building it another way" % z0)
                        continue
                    used.extend(rungs)
            else:
                solid, msg = extrude(s, tol, straight)
                solid = carve(solid, float(s["z0"]), float(s["z0"]) + float(s["h"]))
                ok = join(solid, "the slab at Z%.2f" % s["z0"], soft=bool(marks))
                if not ok:
                    j, (shape, want, n) = marks.pop()   # the newest kept loft is the likeliest culprit: undo it
                    del used[n:]                        # (and everything after it), try its next way; an older one
                    tries[j] = tries.get(j, 0) + 1      # is undone if this one turns out not to be the cause
                    i = j
                    log("The loft below Z%.2f did not sit right; building it another way" % s["z0"])
                    continue
                used.append(s)
                log("Piece %d/%d: slab Z%.2f to Z%.2f, %s" % (i + 1, len(slabs), s["z0"], s["z0"] + s["h"], msg))
            if len(used) > 400:
                emit(e="more than 400 pieces would be needed, which is too many for the layers route")
                return 1
            emit(p=0.8 * (i + 1) / len(slabs))
            if os.environ.get("UNSLICE_DEBUG_CUTS"):
                log("debug: piece %d done at %.1f s" % (i + 1, time.time() - t0))
            i += 1
        if os.environ.get("UNSLICE_DEBUG_CUTS"):
            log("debug: pieces built and joined after %.1f s" % (time.time() - t0))
        fx = ShapeFix_Shape(shape)
        fx.Perform()
        # merging faces that share a surface tidies the STEP, but after some cuts across smooth faces it leaves the
        # solid invalid: then the less tidied versions are tried, keeping the first that reads back valid
        for k, cand in enumerate((lambda: core._unify(fx.Shape(), 1e-6), lambda: fx.Shape(), lambda: shape)):
            c = cand()
            if k < 2 and not BRepCheck_Analyzer(c).IsValid():     # cheaper than writing and reading it back
                continue
            core.write_step(c, spec["out"])
            back = core.read_step(spec["out"])
            solid = any(True for _ in core._explore(back, core.TopAbs_SOLID))
            valid = BRepCheck_Analyzer(back).IsValid()
            if solid and valid:
                if k:
                    log("Faces sharing a surface were left unmerged (merging them made the solid invalid)")
                break
        faces = core._count_faces(back)
        if not (solid and valid):
            emit(e="the prisms did not make one valid solid")
            return 1
        if os.environ.get("UNSLICE_DEBUG_CUTS"):
            log("debug: STEP written and read back after %.1f s" % (time.time() - t0))
        stl_ok, extra = None, {}
        if spec.get("mesh"):
            mesh = trimesh.load(spec["mesh"], force="mesh")
            mean, mx = core.measure_deviation(mesh, back, tol)
            mv = float(abs(mesh.volume)) if mesh.is_watertight else None
        else:                                    # no mesh was made: the STEP is checked against the layers themselves
            tv, tf = tessellate(back, 0.01)
            final = [dict(q, wkt=g.wkt) for q, g in ref.values()] if ref else None
            ref = final or used          # engraving cut: printed layers, with any numeral that was not cut filled
            mean, mx = section_check(trimesh.Trimesh(tv, tf, process=False), ref)
            mv = sum(expected_volume(s) for s in ref)
            if stl_out_wanted(spec):
                stl_ok, extra = save_stl(tv, tf, spec["stl_out"])
        emit(p=1.0)
        if os.environ.get("UNSLICE_DEBUG_CUTS"):
            wz = getattr(section_check, "worst", (0, 0))[1]
            for k, t in enumerate(tools):
                if t["z0"] <= wz <= t["z1"]:
                    log("debug: feature %d (Z%.2f-%.2f, %s) %s at the worst height" % (
                        k, t["z0"], t["z1"], t.get("kind", "tangent"), "cut" if k in carved else "not cut"))
        if mx > float(spec.get("max_dev", 0.3)):
            emit(e="the rebuilt solid is %.3f mm from the %s at worst, at Z%.2f (limit %.3f)" % (
                mx, "rebuilt mesh" if spec.get("mesh") else "printed layers", getattr(section_check, "worst", (0, 0))[1],
                spec["max_dev"]))
            return 1
        from OCP.BRepAdaptor import BRepAdaptor_Surface
        kinds = [BRepAdaptor_Surface(core._cast("Face", f)).GetType().name for f in core._explore(back, core.TopAbs_FACE)]
        planes = sum(k.endswith("Plane") for k in kinds)
        rnd = sum(k.endswith(("Cylinder", "Sphere", "Cone", "Torus")) for k in kinds)
        sv = core._volume(back)
        emit(d={"solid": True, "valid": True, "route": "layers", "faces": faces, "planes": planes, "round": rnd,
                "nurbs": len(kinds) - planes - rnd, "faceted": 0, "max_dev": mx, "mean_dev": mean,
                "dvol": (100.0 * (sv - mv) / mv) if mv else None, "seconds": time.time() - t0,
                "step_volume": sv, "stl_ok": stl_ok, "cut": len(carved), "cuts": len(tools), **extra})
        emit(s="layers route: %d piece(s), %d faces, deviation from the rebuilt mesh %.3f mm mean, %.3f mm max, %.1f s%s"
             % (len(used), faces, mean, mx, time.time() - t0,
                ", engraving: %d of %d numeral(s) cut back in" % (len(carved), len(tools)) if tools else ""))
        return 0
    except Exception as e:  # noqa
        import traceback
        emit(l=traceback.format_exc(limit=4))
        emit(e=str(e) or e.__class__.__name__)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
