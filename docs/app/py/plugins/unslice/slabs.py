# Required Notice: Copyright Matthew Armstrong (https://github.com/The-Dorkknight)
# Licensed under the PolyForm Noncommercial License 1.0.0. No warranty.
"""
slabs — the "layers" STEP route: group the printed layers into slabs whose outline stays the same, so each
slab is one extruded face (holes included) and the STEP has a handful of true planes and cylinders.

Where this comes from: the toolbox's own slicer research (Twoo STEP docs/research/SLICER.md, October 2026)
found that a section on every flat level plus "extrude slabs whose two ends agree, holes included as inner
loops of the face" is the cheap, exact route for prismatic parts (a bracket needed 5 sections at any
tolerance), and that it failed in the toolbox only because a mesh's sections with holes would not loft.
A G-code file is that list of sections already, cut by the slicer at every layer, holes and all; and
slabs are extruded, never lofted. What it cannot do well is a slope or a dome: every layer differs, so
the slabs become the printed staircase. Then the slab count goes over a limit and the surface route
(the toolbox's mesh -> STEP fitter on the rebuilt mesh) is used instead.

The outlines here are exact geometry, not the raster: even-odd fill of the outer-wall loops, grown by half
a line width (shapely), plus any open wall drawn at its width.
"""
from __future__ import annotations

import numpy as np

from . import gcode as G
from . import raster


def raster_geometry(L, grid, fill_holes=50.0, simplify=0.03):
    """For G-code without labels: the layer's drawn area traced back into polygons (to a fraction of a grid cell)."""
    from shapely.geometry import Polygon
    from shapely.ops import unary_union
    c = raster.cv2()
    mask, ox, oy, _n = raster.layer_mask(L, grid, "everything", fill_holes)
    contours, hier = c.findContours(mask, c.RETR_CCOMP, c.CHAIN_APPROX_NONE)
    if hier is None:
        return None
    sub = grid.px / raster.SS
    to_mm = lambda cn: cn.reshape(-1, 2) * sub + [grid.x0 + ox * grid.px + sub / 2, grid.y0 + oy * grid.px + sub / 2]  # noqa
    polys = []
    for i, (cn, hh) in enumerate(zip(contours, hier[0])):
        if hh[3] != -1 or len(cn) < 3:
            continue
        holes = [to_mm(contours[j]) for j in range(len(contours)) if hier[0][j][3] == i and len(contours[j]) >= 3]
        pg = Polygon(to_mm(cn), holes).buffer(0)
        if not pg.is_empty:
            polys.append(pg)
    if not polys:
        return None
    g = unary_union(polys).simplify(simplify, preserve_topology=True)
    return g if not g.is_empty else None


def layer_geometry(L, simplify=0.01, grid=None, fill_holes=50.0):
    """The cross-section of one layer as a shapely (Multi)Polygon, or None if it has no closed outer wall
    (and no grid was given to trace the drawn area instead)."""
    import shapely
    from shapely.geometry import Polygon, LineString
    outer = [p for p in L.paths if p.cat == G.OUTER]
    if not outer:
        return raster_geometry(L, grid, fill_holes) if grid is not None else None
    tol = max(1.5 * float(np.median([p.w for p in outer])), 0.5)
    loops = [(lp, c) for lp, c in raster.chain(outer, tol)]
    closed = [lp for lp, c in loops if c and len(lp) >= 3]
    if not closed:
        return None
    geom = None
    for lp in closed:
        pg = Polygon(lp).buffer(0)
        if pg.is_empty:
            continue
        geom = pg if geom is None else geom.symmetric_difference(pg)      # even-odd: holes are loops inside loops
    if geom is None or geom.is_empty:
        return None
    w = float(np.median([p.w for p in outer]))
    # mitred, like the slicer's own inset: a sharp corner of the model comes back sharp
    geom = geom.buffer(w / 2, join_style=2, mitre_limit=3.0)
    walls = [p for p in L.paths if p.cat in (G.OUTER, G.WALL)]
    lines = [LineString(p.points()) for p in walls if len(p.xy) >= 4]
    if lines:
        thick = shapely.buffer(np.array(lines, dtype=object), np.array([p.w / 2 for p in walls if len(p.xy) >= 4]),
                               quad_segs=4)
        geom = shapely.union_all([geom, *thick])
    if simplify > 0:
        geom = geom.simplify(simplify, preserve_topology=True)
    return geom if not geom.is_empty else None


def _topology(g):
    polys = [g] if g.geom_type == "Polygon" else list(g.geoms)
    return tuple(sorted(len(p.interiors) for p in polys))


def _signature(g):
    """A few numbers that move smoothly when an outline grows, shrinks or slides: sqrt(area), centre."""
    c = g.centroid
    return np.array([np.sqrt(max(g.area, 0.0)), c.x, c.y])


def _pick_sections(zs, sig, tol, cap=24):
    """Douglas-Peucker in height: the fewest layers such that every other layer's signature is within `tol`
    of the straight line between its neighbours. Straight-sided runs (a cone, a chamfer) need two."""
    keep = {0, len(zs) - 1}
    stack = [(0, len(zs) - 1)]
    while stack:
        i, j = stack.pop()
        if j - i < 2:
            continue
        t = (zs[i + 1:j] - zs[i]) / max(zs[j] - zs[i], 1e-9)
        line = sig[i] + (sig[j] - sig[i]) * t[:, None]
        err = np.abs(sig[i + 1:j] - line).max(axis=1)
        k = int(np.argmax(err))
        if err[k] > tol:
            m = i + 1 + k
            keep.add(m)
            stack += [(i, m), (m, j)]
    ks = sorted(keep)
    if len(ks) > cap:                      # too many for one loft: even spacing (the deviation check decides)
        ks = sorted(set(int(round(x)) for x in np.linspace(0, len(zs) - 1, cap)))
    return ks


def _drop_isolated(layers, geoms, log):
    """Islands no layer within two above or below touches are skirts or purge lines; layers left empty go, and the
    layer above an emptied one gets its height from the layer below it (as rebuild.emit does)."""
    from shapely.ops import unary_union
    keep_l, keep_g, gone = [], [], 0
    for i, g in enumerate(geoms):
        near = [geoms[j] for j in range(max(0, i - 2), min(len(geoms), i + 3)) if j != i]
        if not near:
            keep_l.append(layers[i]); keep_g.append(g)
            continue
        nb = unary_union(near).buffer(0.1)
        parts = [p for p in (g.geoms if g.geom_type == "MultiPolygon" else [g]) if p.intersects(nb)]
        gone += (len(g.geoms) if g.geom_type == "MultiPolygon" else 1) - len(parts)
        if parts:
            keep_l.append(layers[i]); keep_g.append(unary_union(parts))
    if gone:
        log("Layers route: %d island(s) no neighbouring layer touched were left out (skirt, purge line)" % gone)
    out = []
    prev_top = None
    for L in keep_l:
        h = L.h if prev_top is None else max(0.02, min(L.h if L.z - prev_top < 1.5 * L.h else L.z - prev_top,
                                                       L.z - prev_top))
        out.append(G.Layer(L.z, h, L.paths))
        prev_top = L.z
    return out, keep_g


# ---------------------------------------------------------------- engraving (optional, 0.2.6) --
def _line_x(p1, p2, p3, p4):
    d1, d2 = p2 - p1, p4 - p3
    den = d1[0] * d2[1] - d1[1] * d2[0]
    if abs(den) < 1e-12:
        return None
    t = ((p3[0] - p1[0]) * d2[1] - (p3[1] - p1[1]) * d2[0]) / den
    return p1 + t * d1


def _sharp_hull(poly, short=1.2, max_add=0.6):
    """The convex hull, with points that are all but in line dropped and short chamfers (engraving that reached a
    corner) extended back to a sharp corner."""
    from shapely.geometry import Polygon
    pts = np.asarray(poly.convex_hull.exterior.coords)[:-1]
    if len(pts) < 3:
        return poly.convex_hull
    changed = True
    while changed and len(pts) > 3:
        changed = False
        n = len(pts)
        for k in range(n):
            a, b, c = pts[k - 1], pts[k], pts[(k + 1) % n]
            if abs((b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])) / max(np.linalg.norm(c - a), 1e-9) < 0.02:
                pts = np.delete(pts, k, 0)
                changed = True
                break
    while len(pts) > 3:
        n = len(pts)
        L = np.linalg.norm(np.roll(pts, -1, 0) - pts, axis=1)
        i = int(np.argmin(L))
        if L[i] > short:
            break
        x = _line_x(pts[(i - 1) % n], pts[i], pts[(i + 2) % n], pts[(i + 1) % n])
        if x is None:
            break
        j = (i + 1) % n
        new = np.array([x if k == i else pts[k] for k in range(n) if k != j])
        cand = Polygon(new)
        if not cand.is_valid or cand.area - Polygon(pts).area > max_add:
            break
        pts = new
    return Polygon(pts)


def _carrier(p):
    """The smooth shape an engraved outline sits in: for a nearly rectangular island its smallest enclosing rectangle
    (always four corners, so neighbouring layers loft cleanly), otherwise the sharpened hull."""
    h = p.convex_hull
    r = h.minimum_rotated_rectangle
    return r if r.area > 0 and h.area / r.area > 0.97 else _sharp_hull(p)


def fill_engraving(g, depth):
    """Fill engraving, text and small notches in one layer's outline, like the toolbox's Texture = peaks fills the
    valleys of a grip: the notches are filled up to the surface they were cut into. Only notches no deeper than
    `depth` mm are filled, so a real step, slot or inside corner of the part stays. Returns (outline, mm2 filled,
    deepest notch filled in mm)."""
    from shapely.geometry import Point
    from shapely.ops import unary_union
    polys = [g] if g.geom_type == "Polygon" else list(g.geoms)
    out, added, deepest = [], 0.0, 0.0
    for p in polys:
        c = _carrier(p)
        gaps = c.difference(p)
        deep = []                                 # notches too deep to be engraving: cut back out of the carrier
        for q in ([gaps] if gaps.geom_type == "Polygon" else list(getattr(gaps, "geoms", []))):
            if q.is_empty:
                continue
            mouth = q.exterior.intersection(c.exterior.buffer(1e-6))   # depth from the notch's own opening,
            edge = mouth if not mouth.is_empty else c.exterior          # not from whichever edge is nearest
            d = max(edge.distance(Point(xy)) for xy in q.exterior.coords)
            if d > depth and q.area >= 0.01:
                deep.append(q)
            else:
                added += q.area
                deepest = max(deepest, d)
        out.append(c.difference(unary_union(deep)) if deep else c)
    res = unary_union(out) if len(out) > 1 else out[0]
    # a deep notch cut back out of the carrier can touch the edge at a single point, leaving a hole that touches the
    # outside (fine for shapely, an invalid solid for OpenCASCADE): open such pinches into the notch they are
    res = res.buffer(-0.005, join_style=2).buffer(0.005, join_style=2)
    return res.simplify(0.01, preserve_topology=True), added, deepest


def _corners(g):
    """Topology for lofting filled (smooth) outlines: islands, holes and corner count must all match."""
    polys = [g] if g.geom_type == "Polygon" else list(g.geoms)
    return tuple(sorted((len(p.interiors), len(p.exterior.coords) - 1) for p in polys))


def _pieces(layers, geoms, tol, loft_tol, topology, base=0):
    """Layers -> pieces (slabs of one outline, lofts through changing ones). `base`: index of layers[0] in the part
    (the elephant-foot allowance applies only to the part's real first layer)."""
    # 1. runs of layers with the same outline
    runs = []                                     # [first layer, last layer, outline]
    first, cur = 0, geoms[0]
    for i in range(1, len(layers)):
        g = geoms[i]
        diff = cur.symmetric_difference(g).area / max(cur.length, 1e-6)   # average distance the edge moved, mm
        squashed_first = base == 0 and first == 0 and i == 1      # the first layer is often squashed wider (elephant foot)
        if diff <= tol * (3 if squashed_first else 1):
            if squashed_first:
                cur = g
            continue
        runs.append([first, i - 1, cur])
        first, cur = i, g
    runs.append([first, len(layers) - 1, cur])
    # 2. neighbouring one-layer runs of the same make-up become a loft (a slope changes every layer)
    pieces = []
    k = 0
    while k < len(runs):
        j = k
        topo = topology(runs[k][2])
        while (j + 1 < len(runs) and runs[j + 1][1] - runs[j + 1][0] <= 2 and runs[j][1] - runs[j][0] <= 2
               and len(topo) == 1 and topology(runs[j + 1][2]) == topo):
            j += 1
        if j - k >= 2:                                       # three or more changing layers: a loft
            idx = list(range(runs[k][0], runs[j][1] + 1))
            zs = np.array([layers[i].z - layers[i].h / 2 for i in idx])
            sig = np.array([_signature(geoms[i]) for i in idx])
            pick = _pick_sections(zs, sig, loft_tol)
            secs = [(float(zs[p]), geoms[idx[p]]) for p in pick]
            # the loft starts at the bottom of its first layer and ends at the top of its last
            secs[0] = (float(layers[idx[0]].z - layers[idx[0]].h), secs[0][1])
            secs[-1] = (float(layers[idx[-1]].z), secs[-1][1])
            # every layer of the run as well: the loft is checked against all of them, not only the ones it was built
            # through, and if it does not follow them the layers themselves are stacked (engraving lives in between)
            lay = [(float(layers[i].z - layers[i].h), float(layers[i].h), geoms[i]) for i in idx]
            pieces.append({"kind": "loft", "sections": secs, "layers": lay})
            k = j + 1
            continue
        a, b, g = runs[k]
        z0 = layers[a].z - layers[a].h
        pieces.append({"kind": "extrude", "z0": float(z0), "h": float(layers[b].z - z0), "geom": g})
        k += 1
    return pieces


def plan(layers, tol=0.05, max_slabs=60, log=lambda s: None, loft_tol=0.02, grid=None, comp=None, fill_holes=50.0, keep_islands=False,
         fill=None, recognise=None, adjust=None):
    """The pieces of the solid, bottom to top: {"kind": "extrude", "z0", "h", "geom"} for runs of layers with one
    outline, {"kind": "loft", "sections": [(z, geom)]} for runs whose single outline changes smoothly (a cone, a
    chamfer, a dome). `comp(is_first_layer) -> (outer, hole)` undoes the slicer's size compensation. None when the part cannot be built this way (a layer without a closed outer wall, islands
    that split or merge on a slope, or more than `max_slabs` pieces). `tol`: average edge movement (mm) still
    counted as 'the same outline'."""
    geoms = []
    for L in layers:
        g = layer_geometry(L, grid=grid, fill_holes=fill_holes)
        if g is None:
            log("Layers route: the layer at Z%.2f has no closed outer wall, so the layers route is not used" % L.z)
            return None
        geoms.append(g)
    if comp is not None:                          # undo the slicer's size compensation (compensation.py)
        from . import compensation
        geoms = [compensation.undo(g, *comp(i == 0)) for i, g in enumerate(geoms)]
    if adjust is not None:                        # e.g. threads.py: find threads, or turn them into plain cylinders
        geoms = adjust(layers, geoms)
    topology = _topology
    if fill and recognise is None:                # engraving filled: smooth outlines, matched corners for lofting
        done = [fill_engraving(g, fill) for g in geoms]
        geoms = [d[0] for d in done]
        vol = sum(d[1] * float(L.h) for d, L in zip(done, layers))
        if vol > 0:
            log("Engraving filled: %d layer(s), %.1f mm3, deepest %.2f mm (notches up to %.1f mm deep are filled)" % (
                sum(1 for d in done if d[1] > 0), vol, max(d[2] for d in done), fill))
        topology = _corners
    if grid is not None and not keep_islands:     # traced (unlabelled) layers: drop skirts and purge lines like the mesh does
        layers, geoms = _drop_isolated(layers, geoms, log)
        if not layers:
            return None
    if recognise is not None:                     # step recognition (recognise.py): smooth runs fitted, the rest as printed
        from . import recognise as _rec
        pieces = _rec.plan(layers, geoms, tol, loft_tol, fill or 1.2, log, lambda ls, gs, b: _pieces(ls, gs, tol, loft_tol, _topology, b),
                           cutoff=recognise)
        if pieces is None:
            return None
    else:
        pieces = _pieces(layers, geoms, tol, loft_tol, topology)
    nl = sum(1 for p in pieces if p["kind"] == "loft")
    if len(pieces) > max_slabs:
        log("Layers route: %d pieces would be needed (islands change on a slope?), more than %d, so the surface "
            "route is used" % (len(pieces), max_slabs))
        return None
    log("Layers route: %d layers -> %d slab(s) of one outline and %d loft(s) through %d section(s)" % (
        len(layers), len(pieces) - nl, nl, sum(len(p["sections"]) for p in pieces if p["kind"] == "loft")))
    return pieces


def to_json(pieces, shift=(0.0, 0.0, 0.0)):
    """For the worker process: plain numbers (WKT), already moved like the mesh was."""
    from shapely import affinity
    mv = lambda g: affinity.translate(g, shift[0], shift[1]).wkt  # noqa: E731
    out = []
    for p in pieces:
        if p["kind"] == "extrude":
            out.append({"kind": "extrude", "z0": p["z0"] + shift[2], "h": p["h"], "wkt": mv(p["geom"])})
        elif p.get("fit"):                            # step recognition: fitted sections as matched points
            from shapely.geometry import Polygon
            q = {"kind": "loft", "fit": p["fit"],
                 "sections": [{"z": z + shift[2], "pts": [[float(x) + shift[0], float(y) + shift[1]] for x, y in pts],
                               "wkt": mv(Polygon(pts))} for z, pts in p["sections"]],
                 "layers": [{"kind": "extrude", "z0": z0 + shift[2], "h": h, "wkt": mv(g)} for z0, h, g in p["layers"]],
                 "printed": [{"kind": "extrude", "z0": z0 + shift[2], "h": h, "wkt": mv(g)} for z0, h, g in p["printed"]],
                 "features": [{"kind": "steps", "z0": f["z0"] + shift[2], "z1": f["z1"] + shift[2], "depth": f["depth"],
                               "ways": [{"bands": [dict(b, o=[b["o"][0] + shift[0], b["o"][1] + shift[1], b["o"][2] + shift[2]])
                                                   for b in w["bands"]]} if "bands" in w else w for w in f["ways"]],
                               "slices": [{"z0": c["z0"] + shift[2], "h": c["h"], "wkt": mv(c["geom"])} for c in f["slices"]],
                               "prisms": [{"z0": c["z0"] + shift[2], "h": c["h"], "tool": mv(c["tool"])}
                                          for c in f["prisms"]]} for f in p["features"]]}
            out.append(q)
        else:
            q = {"kind": "loft", "sections": [{"z": z + shift[2], "wkt": mv(g)} for z, g in p["sections"]]}
            if p.get("layers"):
                q["layers"] = [{"kind": "extrude", "z0": z0 + shift[2], "h": h, "wkt": mv(g)} for z0, h, g in p["layers"]]
            out.append(q)
    return out
