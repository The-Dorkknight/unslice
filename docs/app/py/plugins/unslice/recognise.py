# Required Notice: Copyright Matthew Armstrong (https://github.com/The-Dorkknight)
# Licensed under the PolyForm Noncommercial License 1.0.0. No warranty.
"""
Step recognition (engraving = "recognise", 0.2.7).

A printed layer's outline is the designed part cut through the middle of that layer (CuraEngine's default "slicing
tolerance: middle"). The stair steps on a sloped face are only the way each sample is drawn: as a prism one layer
tall. So instead of smoothing blindly, each run of layers is read as samples:

1. the smooth outline each layer sits in (its "carrier": fill_engraving in slabs.py) is followed up through the
   layers, corner by corner (or point by point round a round outline);
2. each column is fitted against mid-layer height with a smoothing spline. Drift the spline follows within
   FIT_TOL is the slope of the part; a jump it cannot follow is a real step, and the run is split there;
3. what the printed layer lacks below the fitted surface is a feature (engraving, text). On the overhang test the
   notches are either under 0.1 mm (fit noise) or 0.4-0.8 mm (the numerals), with almost nothing between, so a
   0.3 mm cut-off sorts steps from features. Features are cut back in afterwards, one cut per feature.

The worker (slabstep.py) builds each fitted run as one smooth loft through fitted sections ~1 mm apart, checks it at
every printed layer, and falls back to the printed layers for that run if it does not fit.

Limits: only runs whose carriers are convex single outlines without holes (engraving filled) are fitted; anything
else is built as printed (like "keep"). Engraving on level faces is not in the outlines and stays as printed.
"""
from __future__ import annotations

import numpy as np

MIN_RUN = 8          # layers: shorter runs are built as printed
FIT_TOL = 0.25       # mm: worst distance between a printed sample and the fitted surface before a run is split
SIGMA = 0.04         # mm: the trace noise the spline may smooth away (residual rms on the overhang test 0.02-0.045)
SPACING = 1.0        # mm between fitted sections (2 mm let the smooth loft overshoot by 2.4 mm)
ROUND_N = 48         # points round a round carrier
MAX_CORNERS = 12     # more corners than this: the carrier is treated as round
BAND = 1.5           # mm of height per tangent plane when cutting a feature back in
MERGE = 0.05         # mm: average edge movement between layers still cut as one prism
MARGIN = 0.15        # mm below the fitted surface before a notch counts (the fit is 0.02-0.12 mm off the print)


def _ccw(xy):
    a2 = 0.5 * np.sum(xy[:, 0] * np.roll(xy[:, 1], -1) - np.roll(xy[:, 0], -1) * xy[:, 1])
    return xy if a2 > 0 else xy[::-1]


def _corner_pts(g):
    return _ccw(np.asarray(g.exterior.coords, float)[:-1])


def _resample(g, n, near=None):
    """n points evenly round the outline, counter-clockwise, starting nearest `near` (else at the point furthest +X)."""
    xy = _corner_pts(g)
    if near is None:
        c = xy.mean(0)
        k = int(np.argmax(xy[:, 0] - c[0] - np.abs(xy[:, 1] - c[1])))
        start = xy[k]
    else:
        start = np.asarray(near)
    closed = np.vstack([xy, xy[:1]])
    seg = np.hypot(*np.diff(closed, axis=0).T)
    cum = np.concatenate([[0], np.cumsum(seg)])
    # arc-length position of the point on the outline nearest `start`
    best, t0 = 1e18, 0.0
    for k in range(len(xy)):
        a, b = closed[k], closed[k + 1]
        ab = b - a
        u = 0.0 if seg[k] < 1e-12 else float(np.clip(np.dot(start - a, ab) / (seg[k] ** 2), 0, 1))
        d = np.linalg.norm(a + u * ab - start)
        if d < best:
            best, t0 = d, cum[k] + u * seg[k]
    t = (t0 + np.linspace(0, cum[-1], n, endpoint=False)) % cum[-1]
    return np.column_stack([np.interp(t, cum, closed[:, 0]), np.interp(t, cum, closed[:, 1])])


def _align(prev, cur):
    """Roll `cur` (same count, both CCW) so that point k follows point k of `prev`."""
    best, br = 1e18, 0
    for r in range(len(cur)):
        d = np.sum(np.linalg.norm(np.roll(cur, -r, 0) - prev, axis=1))
        if d < best:
            best, br = d, r
    return np.roll(cur, -br, 0)


def _ok(f):
    return (f is not None and f.geom_type == "Polygon" and not f.interiors and f.area > 0.5
            and f.area / max(f.convex_hull.area, 1e-12) > 0.999)


def _mode(f):
    n = len(f.exterior.coords) - 1
    return ("corners", n) if n <= MAX_CORNERS else ("round", ROUND_N)


def _fit(zm, cols):
    """Smoothing spline per column coordinate. cols: (layers, points, 2). Returns (splines, residuals (layers,points))."""
    from scipy.interpolate import UnivariateSpline
    n = len(zm)
    k = 3 if n >= 8 else 1
    sp, res = [], np.zeros(cols.shape[:2])
    for j in range(cols.shape[1]):
        pair = []
        for ax in range(2):
            y = cols[:, j, ax]
            s = UnivariateSpline(zm, y, k=k, s=n * SIGMA ** 2)
            pair.append(s)
            res[:, j] = np.maximum(res[:, j], np.abs(y - s(zm)))
        sp.append(pair)
    return sp, res


def _eval(sp, z):
    return np.array([[float(a(z)), float(b(z))] for a, b in sp])


def _columns(filled, a, b, mode):
    """(layers, points, 2) corresponding points for layers a..b."""
    out, prev = [], None
    for i in range(a, b + 1):
        if mode[0] == "corners":
            p = _corner_pts(filled[i])
            p = p if prev is None else _align(prev, p)
        else:
            p = _resample(filled[i], ROUND_N, None if prev is None else prev[0])
        out.append(p)
        prev = p
    return np.array(out)


def _features(layers, printed, fitted_polys, a, cutoff, depth):
    """Notches below the fitted surface, grouped into features over neighbouring layers."""
    from shapely.geometry import Point
    pieces, depths = [], []          # (layer index, polygon, depth)
    for i, R in enumerate(fitted_polys):
        g = printed[a + i]
        # what the printed layer lacks more than MARGIN below the fitted surface (the thin margin the fit leaves all
        # round would otherwise join every numeral into one ring), each piece then grown back up to the surface;
        # narrow strokes survive because only depth is tested here, not width
        whole = R.difference(g)
        core = R.buffer(-MARGIN, join_style=2).difference(g)
        found = []
        for c in ([core] if core.geom_type == "Polygon" else list(getattr(core, "geoms", []))):
            if c.is_empty or c.area < 0.005:
                continue
            q = whole.intersection(c.buffer(MARGIN + 0.03, join_style=2))
            if q.geom_type != "Polygon":
                q = max(getattr(q, "geoms", []) or [c], key=lambda t: t.area)
            found.append((q, c))
        if found:                                 # pieces grown back may touch: one piece each
            from shapely.ops import unary_union as _uu
            u = _uu([q for q, _ in found])
            cores = _uu([c for _, c in found])
            found = [(t, t.intersection(cores)) for t in ([u] if u.geom_type == "Polygon" else
                                                           [t for t in u.geoms if t.geom_type == "Polygon"])]
        for q, core_q in found:
            if q.is_empty or q.area < 0.01:
                continue
            mouth = q.exterior.intersection(R.exterior.buffer(0.01))   # depth from the notch's own opening
            edge = mouth if not mouth.is_empty else R.exterior
            d = max(edge.distance(Point(c)) for c in q.exterior.coords)
            depths.append(d)
            if cutoff < d <= depth + 0.3:
                pieces.append((i, q, d, core_q))
    parent = list(range(len(pieces)))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    for x in range(len(pieces)):
        for y in range(x + 1, len(pieces)):
            if abs(pieces[x][0] - pieces[y][0]) == 1 and pieces[x][1].buffer(0.05).intersects(pieces[y][1]):
                parent[find(x)] = find(y)
    groups = {}
    for x in range(len(pieces)):
        groups.setdefault(find(x), []).append(pieces[x])
    feats = []
    for grp in groups.values():
        slices = []
        for i, q, d, cq in sorted(grp, key=lambda t: t[0]):
            L = layers[a + i]
            R = fitted_polys[i]
            # the cut reaches 0.35 mm out past the surface so it opens cleanly; the two parts overlap by 0.02 mm, or
            # they meet along a hairline and come apart
            tool = q.buffer(0.01, join_style=2).union(q.buffer(0.35, join_style=2).difference(R.buffer(-0.02, join_style=2)))
            tool = tool.simplify(0.02)
            if tool.geom_type != "Polygon":
                tool = max(getattr(tool, "geoms", [q]), key=lambda t: t.area)
            slices.append({"z0": float(L.z - L.h), "h": float(L.h), "geom": q, "tool": tool, "core": cq})
        # the cutting tool: neighbouring layers whose outline barely changes become one taller prism (a vertical
        # stroke of a digit is one prism, not one per layer): fewer, simpler cuts
        prisms = []
        for c in slices:
            t = c["tool"]
            if prisms and abs(prisms[-1]["z0"] + prisms[-1]["h"] - c["z0"]) < 1e-6:
                last = prisms[-1]["tool"]
                if last.symmetric_difference(t).area / max(last.length, 1e-6) < MERGE:
                    prisms[-1]["h"] += c["h"]
                    prisms[-1]["tool"] = last.union(t).simplify(0.03) if last.union(t).geom_type == "Polygon" else last
                    continue
            prisms.append({"z0": c["z0"], "h": c["h"], "tool": t})
        f = {"kind": "steps", "z0": slices[0]["z0"], "z1": slices[-1]["z0"] + slices[-1]["h"], "prisms": prisms,
             "depth": float(max(t[2] for t in grp)), "slices": slices, "ways": [{"steps": 1}]}
        tan = _tangent(slices, fitted_polys, layers, a, f["depth"])
        if tan is not None:
            f["ways"] = [{"bands": tan["bands"]}, {"steps": 1}]     # tangent-plane bands first, as printed if not
        feats.append(f)
    return feats, np.array(depths)


def _tangent(slices, fitted_polys, layers, a, depth):
    """The feature as the CAD cut it most likely was: a flat sketch on the face's tangent plane, extruded along the
    face normal. The sketch is built from where each layer's notch opens on the fitted surface (its mouth): the
    stretch along the face at that height, by the height of the layer measured up the face. None on level faces or
    when the mouths do not lie on one plane."""
    from shapely.geometry import box
    from shapely.ops import unary_union
    rows = []                                     # (z bottom, z top, mouth points (k, 2))
    for c in slices:
        z0 = c["z0"]
        R = None
        for i, L in enumerate(layers[a:a + len(fitted_polys)]):
            if abs(float(L.z - L.h) - z0) < 1e-6:
                R = fitted_polys[i]
                break
        if R is None:
            return None
        m = c["geom"].intersection(R.exterior.buffer(0.03))
        pts = [xy for gg in getattr(m, "geoms", [m]) if not gg.is_empty for xy in np.asarray(gg.exterior.coords if gg.geom_type == "Polygon" else gg.coords)]
        if len(pts) < 2:
            continue
        cq = c.get("core")                       # one span per separate part of the stroke (never across a gap)
        parts = [t for t in getattr(cq, "geoms", [cq]) if cq is not None and not t.is_empty and t.geom_type == "Polygon"]
        spans = [np.asarray(t.exterior.coords) for t in parts] or [np.array(pts)]
        rows.append((z0, z0 + c["h"], np.array(pts), spans))
    if len(rows) < 2:
        _tangent.why = ["too few rows"]
        return None
    why = _tangent.why = []
    cen = np.array(fitted_polys[len(fitted_polys) // 2].centroid.coords[0])
    # bands up the face, each with its own plane: one plane for a whole numeral sits up to 0.4 mm off a face this
    # curved (radius ~11 mm over 6 mm), so its flat floor cuts too deep at the ends; 1.5 mm bands sit ~0.03 mm off
    groups, cur = [], []
    for r in rows:
        if cur and r[1] - cur[0][0] > BAND + 1e-6:
            groups.append(cur)
            cur = []
        cur.append(r)
    if cur:
        if groups and len(cur) < 3:
            groups[-1] += cur
        else:
            groups.append(cur)
    bands = []
    for gi, grp in enumerate(groups):
        # the plane from this band's mouths plus one row either side (steadier at the band's edges)
        k0 = rows.index(grp[0])
        near = rows[max(0, k0 - 1):k0 + len(grp) + 1]
        P = np.vstack([np.column_stack([r[2], np.full(len(r[2]), (r[0] + r[1]) / 2)]) for r in near])
        o = P.mean(0)
        _, sv, vt = np.linalg.svd(P - o)
        n = vt[2]
        flat = sv[2] / np.sqrt(len(P))
        if abs(n[2]) > 0.9 or flat > 0.1:
            why.append("level" if abs(n[2]) > 0.9 else "not flat (%.2f mm)" % flat)
            return None
        if np.dot(n[:2], o[:2] - cen) < 0:        # outward
            n = -n
        u = np.cross([0, 0, 1.0], n)
        u /= np.linalg.norm(u)
        v = np.cross(n, u)
        rects = []
        for j, (z0, z1, pts, spans) in enumerate(grp):
            # on the plane, height alone sets v, so neighbouring layers meet; the band's outer rows reach a little
            # past it so neighbouring bands overlap instead of leaving a sliver
            lo = z0 - (0.05 if j == 0 and gi > 0 else 0.0)
            hi = z1 + (0.05 if j == len(grp) - 1 and gi < len(groups) - 1 else 0.0)
            v0, v1 = (lo - o[2]) / v[2], (hi - o[2]) / v[2]
            for span in spans:
                uu = (np.column_stack([span, np.full(len(span), z0)]) - o) @ u
                rects.append(box(uu.min(), min(v0, v1), uu.max(), max(v0, v1)))
        sk = unary_union([r.buffer(0.01, join_style=2) for r in rects]).buffer(-0.01, join_style=2).simplify(0.06)
        parts = [sk] if sk.geom_type == "Polygon" else [q for q in getattr(sk, "geoms", []) if q.geom_type == "Polygon"]
        for q in parts:
            if q.area > 0.005:
                bands.append({"o": o.tolist(), "u": u.tolist(), "v": v.tolist(), "n": n.tolist(), "wkt": q.wkt,
                              "dn": depth * float(np.hypot(n[0], n[1]))})
    if not bands:
        why.append("no sketch")
        return None
    return {"bands": bands, "dn": max(b["dn"] for b in bands)}


def _smooth_piece(layers, printed, filled, a, b, mode, cutoff, depth):
    """One fitted run as a piece, or (None, worst residual, layer index of it) when the fit is not good enough."""
    from shapely.geometry import Polygon
    zm = np.array([layers[i].z - layers[i].h / 2 for i in range(a, b + 1)])
    cols = _columns(filled, a, b, mode)
    if np.ptp(cols, axis=0).max() < 0.1:          # the outline does not move: a plain slab is exact and cheaper
        return None, 0.0, None
    sp, res = _fit(zm, cols)
    worst = float(res.max())
    if worst > FIT_TOL:
        return None, worst, a + int(np.unravel_index(np.argmax(res), res.shape)[0])
    zb, zt = float(layers[a].z - layers[a].h), float(layers[b].z)
    n = max(3, int(round((zt - zb) / SPACING)) + 1)
    secs = [(float(z), _eval(sp, z)) for z in np.linspace(zb, zt, n)]
    fitted = [Polygon(_eval(sp, z)).buffer(0) for z in zm]
    feats, depths = _features(layers, printed, fitted, a, cutoff, depth)
    piece = {"kind": "loft", "fit": mode[0], "sections": secs,
             "layers": [(float(layers[a + i].z - layers[a + i].h), float(layers[a + i].h), fitted[i])
                        for i in range(len(fitted))],
             "printed": [(float(layers[i].z - layers[i].h), float(layers[i].h), printed[i]) for i in range(a, b + 1)],
             "features": feats, "worst": worst, "depths": depths}
    return piece, worst, None


def plan(layers, printed, tol, loft_tol, depth, log, build_printed, cutoff=0.3):
    """Pieces bottom to top: fitted runs (smooth lofts with their features) and, between them, the printed layers
    built by `build_printed(layers, geoms, base_index)` as in "keep"."""
    from . import slabs
    filled = [slabs.fill_engraving(g, depth)[0] for g in printed]
    good = [i > 0 and _ok(f) for i, f in enumerate(filled)]       # layer 0: often squashed wider (elephant foot)
    # 1. candidate runs: neighbouring good layers of the same make-up whose outline drifts, not jumps
    runs, i = [], 0
    while i < len(layers):
        if not good[i]:
            i += 1
            continue
        j, m = i, _mode(filled[i])
        while (j + 1 < len(layers) and good[j + 1] and _mode(filled[j + 1]) == m
               and filled[j].symmetric_difference(filled[j + 1]).area / max(filled[j].length, 1e-6) < 0.6
               and filled[j].hausdorff_distance(filled[j + 1]) < 1.5):
            j += 1
        runs.append((i, j, m))
        i = j + 1
    # 2. fit each run; split where a real step breaks the fit
    smooth, todo = [], [r for r in runs if r[1] - r[0] + 1 >= MIN_RUN]
    while todo:
        a, b, m = todo.pop(0)
        piece, worst, at = _smooth_piece(layers, printed, filled, a, b, m, cutoff, depth)
        if piece is not None:
            smooth.append((a, b, piece))
            continue
        if at is None:
            continue
        cut = max(a + 1, min(b, at))                     # the step is between layer at-1 and at (or at and at+1)
        for lo, hi in ((a, cut - 1), (cut, b)):
            if hi - lo + 1 >= MIN_RUN:
                todo.append((lo, hi, m))
        log("Step recognition: a real step at Z%.2f (%.2f mm off the fitted surface): the run is split there" % (
            layers[at].z, worst))
    smooth.sort(key=lambda t: t[0])
    if not smooth:
        log("Step recognition: no run of layers could be fitted (the outlines change shape or carry holes); "
            "built as printed")
    # 3. pieces in order: printed stretches between fitted runs
    pieces, k = [], 0
    for a, b, piece in smooth:
        if a > k:
            sub = build_printed(layers[k:a], printed[k:a], k)
            if sub is None:
                return None
            pieces += sub
        dep = piece.pop("depths")
        f = piece["features"]
        log("Step recognition: Z%.2f to Z%.2f (%d layers, %s): one smooth surface, worst printed layer %.3f mm off it; "
            "%d feature(s) %s to cut back in; %d notch(es) %.2f mm or shallower read as layer steps" % (
                piece["sections"][0][0], piece["sections"][-1][0], b - a + 1,
                "%d corners" % len(piece["sections"][0][1]) if piece["fit"] == "corners" else "round",
                piece.pop("worst"), len(f),
                "%.2f-%.2f mm deep" % (min(x["depth"] for x in f), max(x["depth"] for x in f)) if f else "",
                int(np.sum(dep <= cutoff)) if len(dep) else 0, cutoff))
        pieces.append(piece)
        k = b + 1
    if k < len(layers):
        sub = build_printed(layers[k:], printed[k:], k)
        if sub is None:
            return None
        pieces += sub
    return pieces
