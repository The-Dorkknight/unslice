# Required Notice: Copyright Matthew Armstrong (https://github.com/The-Dorkknight)
# Licensed under the PolyForm Noncommercial License 1.0.0. No warranty.
"""
Engraving as tangent extrude-cuts (0.2.6, "engraving = cut").

Engraved text on a printed part lives in the gaps between a layer's outline and the smooth shape it was cut into. The
layers route can build that smooth shape cheaply (slabs.fill_engraving, the same idea as the toolbox's Texture = peaks
filling a grip). This module traces the engraving first, so it can be cut back in afterwards the way a CAD user would:
one sketch per numeral on a plane tangent to the face, extruded inwards to the engraving's depth.

    1. trace: in every layer, the filled outline minus the printed one; small pieces that overlap from one layer to
       the next are one numeral (or one group of touching digits);
    2. plane: the points where those pieces meet the filled surface (the numeral's mouth) are on the face; a plane
       through them (least squares) is the sketch plane, its normal turned to point out of the part;
    3. sketch: every piece is projected onto that plane and the projections are merged into one outline, simplified
       so its edges are few (each edge is a side face the cut must intersect with the part: about 2 s per numeral on
       a lofted face, ten times that on the whole part, so the worker cuts each piece before it joins the stack);
    4. depth: the 95th percentile of how far the pieces reach below the plane.

Limits, said plainly: a flat sketch on a curved face is off by the face's sag over the numeral (about 0.07 mm for a
5 mm digit on a 45 mm radius); the floor of each cut is flat at one depth; engraving on a level face (top or bottom)
is not cut, because its sketch plane would lie on a layer plane, the case where OpenCASCADE's booleans fail - it stays
filled and the report says so.
"""
from __future__ import annotations

import numpy as np

SIMPLIFY = 0.05     # mm, outline simplification: fewer edges, faster cuts
LEVEL = 0.9         # |normal z| above this: a level face, not cut
BAND = 2.0          # mm of height per sketch: one tangent plane per band of a numeral
MARGIN = 0.3        # mm, the sketch starts this far outside the surface so the cut opens cleanly


def trace(layers, comp, depth, shift, log=lambda s: None):
    """Cuts for the worker: [{"o", "u", "v", "n", "wkt", "depth", "z0", "z1"}], plus how many were left filled."""
    from shapely import affinity
    from shapely.geometry import Point, Polygon
    from shapely.geometry.polygon import orient
    from shapely.ops import unary_union
    from . import compensation, slabs

    pieces = []
    for i, L in enumerate(layers):
        g = slabs.layer_geometry(L)
        if g is None:
            continue
        if comp:
            g = compensation.undo(g, *comp(i == 0))
        f, added, _ = slabs.fill_engraving(g, depth)
        if added <= 0:
            continue
        e = f.difference(g).buffer(-0.01).buffer(0.01)
        z = float(L.z - L.h / 2) + shift[2]
        fb = affinity.translate(f, shift[0], shift[1]).boundary
        for q in ([e] if e.geom_type == "Polygon" else list(getattr(e, "geoms", []))):
            if q.area >= 0.02:
                pieces.append((z, affinity.translate(q, shift[0], shift[1]), fb, float(L.h)))
    # numerals: pieces that overlap in neighbouring layers (union-find)
    par = list(range(len(pieces)))

    def root(a):
        while par[a] != a:
            par[a] = par[par[a]]
            a = par[a]
        return a
    order = sorted(range(len(pieces)), key=lambda k: pieces[k][0])
    for ia, a in enumerate(order):
        for b in order[ia + 1:]:
            dz = pieces[b][0] - pieces[a][0]
            if dz > 0.45:
                break
            if dz > 0 and pieces[a][1].buffer(0.05).intersects(pieces[b][1]):
                par[root(a)] = root(b)
    groups = {}
    for k in range(len(pieces)):
        groups.setdefault(root(k), []).append(pieces[k])
    bands = []                                    # each numeral in bands up the face: a flat sketch on a curved face
    for gs in groups.values():                    # is off by its sag, which grows with the square of its length
        gs = sorted(gs, key=lambda p: p[0])
        z0 = gs[0][0]
        cur = []
        for p in gs:
            if cur and p[0] - z0 > BAND:
                bands.append(cur)
                cur, z0 = [], p[0]
            cur.append(p)
        if cur:
            bands.append(cur)
    cuts, level = [], 0
    for gs in bands:
        mouth, inner = [], []
        for z, q, fb, h in gs:
            for x, y in q.exterior.coords:
                (mouth if fb.distance(Point(x, y)) < 0.03 else inner).append((x, y, z))
        if len(mouth) < 6 or len(inner) < 3:
            continue
        M, I = np.array(mouth), np.array(inner)
        c = M.mean(0)
        _, _, vt = np.linalg.svd(M - c)
        n = vt[2]
        if np.dot(I.mean(0) - c, n) > 0:
            n = -n                                    # out of the part
        if abs(n[2]) > LEVEL:
            level += 1
            continue
        u = vt[0]
        v = np.cross(n, u)
        d = np.array([n[0], n[1], 0.0])          # cut straight in, level, the way text is usually modelled: each
        d /= np.linalg.norm(d)                    # printed layer's notch is level, so this matches the print
        dn = float(d @ n)

        def flat(P):                              # onto the sketch plane along the cut direction, so cutting back
            Q = P - np.outer((P - c) @ n / dn, d)  # along it lands exactly on the traced strip
            return np.c_[(Q - c) @ u, (Q - c) @ v]
        polys, below = [], []
        for z, q, fb, h in gs:
            # the piece is a slab h high: project its bottom and its top, and the band between them, so the
            # layers above and below meet exactly (on a face tilted towards level a layer covers a wide band)
            for zz in (z - h / 2, z + h / 2):
                P = np.array([(x, y, zz) for x, y in q.exterior.coords])
                Q = Polygon(flat(P)).buffer(0)
                if not Q.is_empty:
                    polys.append(Q)
            P0 = np.array([(x, y, z - h / 2) for x, y in q.exterior.coords])
            P1 = P0 + [0.0, 0.0, h]
            F0, F1 = flat(P0), flat(P1)
            for k in range(len(F0) - 1):
                quad = Polygon([F0[k], F0[k + 1], F1[k + 1], F1[k]]).buffer(0)
                if not quad.is_empty:
                    polys.append(quad)
            below.extend(-((P0 - c) @ n) / dn)     # how far behind the face, along the cut
        out = unary_union(polys).buffer(0.01).buffer(-0.01).simplify(SIMPLIFY)
        deep = float(np.percentile(below, 95))
        allp = np.array([(x, y, z) for z, q, fb, h in gs for x, y in q.exterior.coords])
        deep_n = float(np.percentile(-(allp - c) @ n, 95))
        if out.is_empty or deep < 0.05:
            continue
        zs = [p[0] for p in gs]
        flats = []                                # each traced strip, flattened, to give each part only its own
        for z, q, fb, h in gs:
            P = np.array([(x, y, z) for x, y in q.exterior.coords])
            flats.append((z, q, h, Polygon(flat(P)).buffer(0)))
        for o in ([out] if out.geom_type == "Polygon" else list(out.geoms)):
            mine = [(z, q, h) for z, q, h, F in flats if not F.is_empty and F.intersects(o)]
            if o.area > 0.05 and o.is_valid and mine:
                cuts.append({"o": c.tolist(), "u": u.tolist(), "v": v.tolist(), "n": n.tolist(),
                             "wkt": orient(o, 1.0).wkt,
                             # tried in this order; the worker keeps the one that matches the printed layers
                             "ways": [{"d": d.tolist(), "depth": deep}, {"d": n.tolist(), "depth": deep_n}],
                             "slices": [{"z0": z - h / 2, "h": h, "wkt": q.wkt} for z, q, h in mine],
                             "z0": min(m[0] for m in mine) - 0.5 - max(deep, deep_n),
                             "z1": max(m[0] for m in mine) + 0.5 + max(deep, deep_n)})
    log("Engraving traced: %d numeral(s) to cut back in%s" % (
        len(cuts), ", %d on level faces left filled" % level if level else ""))
    return cuts, level
