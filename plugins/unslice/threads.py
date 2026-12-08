# Required Notice: Copyright Matthew Armstrong (https://github.com/The-Dorkknight)
# Licensed under the PolyForm Noncommercial License 1.0.0. No warranty.
"""
Thread detection (0.2.8).

A screw thread printed upright looks, layer by layer, like the same lumpy circle turned a little further each layer:
a helix cut at height z is the thread's profile wrapped once round the axis, and one layer up it has turned by
360 deg x layer height / lead. Engraving, knurling, a hex or a slot never does that at a steady rate. So:

1. every round-ish loop of every layer (outer boundaries and holes, after the slicer's size tweaks are undone) is
   followed up through the layers by its centre and size;
2. about the run's common centre each loop becomes a radius-by-angle curve r(theta);
3. each layer is lined up with the one below by rotation alone (circular cross-correlation). A thread turns by the
   same angle every layer, so the cumulative angle against height is a straight line, and once turned, neighbouring
   layers match;
4. what Unslice hands back is what you would model the thread from in CAD: the axis, the major (crest) and minor (root)
   diameters averaged over the run, the pitch from the turning rate, the hand, the number of starts, and the nearest
   standard size. The helix itself is left to the CAD program's thread tool.

Checks a run must pass (all of them), in millimetres at the crest radius rather than degrees, because the same angle
error matters more on a big thread than a small one:
  - the profile is deep enough to be a thread (MIN_DEPTH) and the run covers at least MIN_TURNS of the pitch;
  - steady rate: the cumulative angle stays within DRIFT_MM of a straight line;
  - small leftover: turned onto the layer below, a layer matches it to LEFTOVER_MM rms;
  - it really turns: at least MIN_DEG per layer (a hex nut or a slot does not turn at all).
Only threads whose axis is upright (printed standing) are found; a thread printed lying down has its profile in the
layer outlines themselves and is left as printed.

This module is plain numpy and shapely: no CAD kernel, a few milliseconds per layer.
"""
from __future__ import annotations

import math

import numpy as np

N_ANGLES = 360          # samples round a loop
MIN_DEPTH = 0.2         # mm, crest radius minus root radius
MIN_TURNS = 1.5         # the run must be at least this many pitches tall
MIN_LAYERS = 6
DRIFT_MM = 0.2          # mm at the crest radius: about half a line width
LEFTOVER_MM = 0.08      # mm rms between a layer and the one below, once turned
MIN_DEG = 1.0           # degrees per layer
MAX_STARTS = 4

# (name, nominal major diameter mm, pitch mm): ISO metric coarse and common fine, and common unified sizes
STANDARDS = [("M%g" % d, d, p) for d, ps in (
    (1.6, (0.35,)), (2, (0.4,)), (2.5, (0.45,)), (3, (0.5,)), (3.5, (0.6,)), (4, (0.7, 0.5)), (5, (0.8, 0.5)),
    (6, (1.0, 0.75)), (8, (1.25, 1.0)), (10, (1.5, 1.25, 1.0)), (12, (1.75, 1.5, 1.25)), (14, (2.0, 1.5)),
    (16, (2.0, 1.5)), (18, (2.5, 2.0, 1.5)), (20, (2.5, 2.0, 1.5)), (22, (2.5, 2.0, 1.5)), (24, (3.0, 2.0)),
    (27, (3.0, 2.0)), (30, (3.5, 2.0)), (33, (3.5, 2.0)), (36, (4.0, 3.0)), (42, (4.5, 3.0)), (48, (5.0, 3.0)))
    for p in ps] + [
    ("#4-40 UNC", 2.845, 25.4 / 40), ("#6-32 UNC", 3.505, 25.4 / 32), ("#8-32 UNC", 4.166, 25.4 / 32),
    ("#10-24 UNC", 4.826, 25.4 / 24), ("#10-32 UNF", 4.826, 25.4 / 32), ("1/4-20 UNC", 6.35, 25.4 / 20),
    ("1/4-28 UNF", 6.35, 25.4 / 28), ("5/16-18 UNC", 7.938, 25.4 / 18), ("5/16-24 UNF", 7.938, 25.4 / 24),
    ("3/8-16 UNC", 9.525, 25.4 / 16), ("3/8-24 UNF", 9.525, 25.4 / 24), ("1/2-13 UNC", 12.7, 25.4 / 13),
    ("1/2-20 UNF", 12.7, 25.4 / 20), ("5/8-11 UNC", 15.875, 25.4 / 11), ("3/4-10 UNC", 19.05, 25.4 / 10)]


def _loops(g):
    """(kind, ring, polygon index, hole index or None) for every loop of a layer outline."""
    polys = [g] if g.geom_type == "Polygon" else [p for p in getattr(g, "geoms", []) if p.geom_type == "Polygon"]
    for pi, p in enumerate(polys):
        yield "external", p.exterior, pi, None
        for hi, r in enumerate(p.interiors):
            yield "internal", r, pi, hi


def _profile(ring, c):
    """Radius by angle (N_ANGLES samples) of a loop about centre c, or None if the loop is not star-shaped about c."""
    xy = np.asarray(ring.coords)[:-1] - c
    if len(xy) < 8:
        return None
    # densify so the angle steps are small
    seg = np.diff(np.vstack([xy, xy[:1]]), axis=0)
    n = np.maximum(1, (np.hypot(seg[:, 0], seg[:, 1]) / 0.05).astype(int))
    pts = np.vstack([xy[k] + seg[k] * (np.arange(n[k])[:, None] / n[k]) for k in range(len(xy))])
    a = np.arctan2(pts[:, 1], pts[:, 0])
    r = np.hypot(pts[:, 0], pts[:, 1])
    da = np.diff(np.unwrap(np.append(a, a[0])))
    turn = da.sum()
    if abs(abs(turn) - 2 * math.pi) > 0.1:                 # the centre is not inside the loop
        return None
    if np.mean(np.sign(da) != np.sign(turn)) > 0.05:        # folds back on itself: not star-shaped
        return None
    o = np.argsort(a)
    grid = np.linspace(-math.pi, math.pi, N_ANGLES, endpoint=False)
    return np.interp(grid, a[o], r[o], period=2 * math.pi)


def _shift(a, b, starts):
    """The angle d that best turns profile a onto profile b (b(theta) ~ a(theta - d)), restricted to |d| < pi/starts,
    and the rms leftover after turning."""
    A, B = a - a.mean(), b - b.mean()
    corr = np.fft.ifft(np.fft.fft(B) * np.conj(np.fft.fft(A))).real
    step = 2 * math.pi / len(a)
    lim = int(len(a) / (2 * starts))
    idx = np.r_[0:lim, len(a) - lim:len(a)]
    k = int(idx[np.argmax(corr[idx])])
    y0, y1, y2 = corr[k - 1], corr[k], corr[(k + 1) % len(a)]            # parabola through the peak
    den = y0 - 2 * y1 + y2
    frac = 0.5 * (y0 - y2) / den if abs(den) > 1e-12 else 0.0
    s = k + frac
    if s > len(a) / 2:
        s -= len(a)
    d = s * step
    turned = np.interp(np.arange(len(a)) - s, np.arange(len(a)), a, period=len(a))
    return d, float(np.sqrt(np.mean((b - turned) ** 2)))


def _standard(major, pitch):
    best = None
    for name, d, p in STANDARDS:
        if abs(p - pitch) <= 0.08 * p and abs(d - major) <= max(0.45, 0.07 * d):
            score = abs(p - pitch) / p + abs(d - major) / d
            if best is None or score < best[0]:
                best = (score, name, d, p)
    return None if best is None else {"name": best[1], "major": best[2], "pitch": best[3]}


def detect(layers, geoms, log=lambda s: None):
    """Threads in a stack of layer outlines. `layers` have .z (top) and .h; `geoms` are their outlines (shapely),
    with the slicer's size tweaks already undone. Returns a list of dicts (see describe())."""
    from shapely.geometry import Polygon
    # 1. round-ish loops, followed up through the layers
    chains = []                                   # each: list of (layer index, kind, ring, poly idx, hole idx, centre, rmean)
    open_ = []
    for i, g in enumerate(geoms):
        if i == 0 or g is None or g.is_empty:     # the first layer is often squashed wider
            open_ = []
            continue
        nxt = []
        for kind, ring, pi, hi in _loops(g):
            poly = Polygon(ring)
            if poly.area < math.pi * 0.75 ** 2 or poly.area > math.pi * 75 ** 2:
                continue
            c = np.array(poly.centroid.coords[0])
            rmean = math.sqrt(poly.area / math.pi)
            xy = np.asarray(ring.coords)[:-1] - c
            rr = np.hypot(xy[:, 0], xy[:, 1])
            if rr.max() - rr.min() > 0.35 * rmean:   # not round-ish
                continue
            item = (i, kind, ring, pi, hi, c, rmean)
            for ch in open_:
                j, k2, _, _, _, c2, r2 = ch[-1]
                if j == i - 1 and k2 == kind and np.hypot(*(c - c2)) < 0.6 and abs(rmean - r2) < 0.3:
                    ch.append(item)
                    nxt.append(ch)
                    break
            else:
                ch = [item]
                chains.append(ch)
                nxt.append(ch)
        open_ = nxt
    found = []
    for ch in chains:
        if len(ch) < MIN_LAYERS:
            continue
        t = _check(ch, layers)
        if t:
            found.append(t)
    for k, t in enumerate(found):
        t["index"] = k + 1
        log("Thread %d: %s (axis position on the printer bed; the _threads.txt file gives it as in the STEP/STL)"
            % (k + 1, describe(t)))
    return found


def _check(ch, layers):
    cen = np.mean([it[5] for it in ch], axis=0)          # the run's common centre: the per-layer wobble averages out
    profs = [_profile(it[2], cen) for it in ch]
    if any(p is None for p in profs):
        return None
    P = np.array(profs)
    depth = float(np.median(P.max(1) - P.min(1)))
    if depth < MIN_DEPTH:
        return None
    # number of starts: the strongest low harmonic of the profile round the loop
    spec = np.abs(np.fft.rfft(P - P.mean(1, keepdims=True), axis=1)).mean(0)
    starts = int(np.argmax(spec[1:MAX_STARTS + 1]) + 1)
    d, left = [], []
    for a, b in zip(P[:-1], P[1:]):
        x, y = _shift(a, b, starts)
        d.append(x)
        left.append(y)
    d, left = np.array(d), np.array(left)
    zs = np.array([layers[it[0]].z - layers[it[0]].h / 2 for it in ch])
    phi = np.concatenate([[0.0], np.cumsum(d)])
    rate, off = np.polyfit(zs, phi, 1)                    # radians per mm of height
    crest = float(np.median(np.percentile(P, 98, axis=1)))
    root = float(np.median(np.percentile(P, 2, axis=1)))
    drift = float(np.max(np.abs(phi - (rate * zs + off))) * crest)
    per_layer = float(np.degrees(np.median(np.abs(d))))
    lead = 2 * math.pi / abs(rate) if abs(rate) > 1e-9 else float("inf")
    pitch = lead / starts
    height = float(zs[-1] - zs[0])
    ok = (per_layer >= MIN_DEG and drift <= DRIFT_MM and float(np.sqrt(np.mean(left ** 2))) <= LEFTOVER_MM
          and height >= MIN_TURNS * pitch and 0.2 <= pitch <= 12)
    if not ok:
        return None
    first, last = ch[0][0], ch[-1][0]
    t = {"kind": ch[0][1], "centre": [float(cen[0]), float(cen[1])],
         "z0": float(layers[first].z - layers[first].h), "z1": float(layers[last].z),
         "major": 2 * crest, "minor": 2 * root, "pitch": float(pitch), "lead": float(lead), "starts": starts,
         "hand": "right" if rate > 0 else "left", "deg_per_layer": per_layer, "drift_mm": drift,
         "leftover_mm": float(np.sqrt(np.mean(left ** 2))), "layers": [it[0] for it in ch],
         "loops": [(it[0], it[3], it[4]) for it in ch]}
    t["standard"] = _standard(t["major"], t["pitch"])
    return t


def describe(t, shift=(0.0, 0.0, 0.0)):
    std = t.get("standard")
    name = (std["name"] + " x %g" % std["pitch"]) if std and not std["name"].endswith(("UNC", "UNF")) else \
        (std["name"] if std else "pitch %.2f mm, no standard size within 7 %%" % t["pitch"])
    return ("%s%s %s thread, %s-hand%s: major %.2f mm, minor %.2f mm, pitch %.3f mm; axis at X%.2f Y%.2f, "
            "Z%.2f to Z%.2f (%d layers turning %.1f deg each, steady to %.2f mm, leftover %.3f mm rms)" % (
                "close to " if std else "", name, t["kind"], t["hand"],
                ", %d starts" % t["starts"] if t["starts"] > 1 else "", t["major"], t["minor"], t["pitch"],
                t["centre"][0] + shift[0], t["centre"][1] + shift[1], t["z0"] + shift[2], t["z1"] + shift[2],
                len(t["layers"]), t["deg_per_layer"], t["drift_mm"], t["leftover_mm"]))


def short_name(t):
    std = t.get("standard")
    hand = "RH" if t["hand"] == "right" else "LH"
    if std:
        base = std["name"] if std["name"].endswith(("UNC", "UNF")) else "%s x %g" % (std["name"], std["pitch"])
    else:
        base = "D%.1f x %.2f" % (t["major"], t["pitch"])
    return "%s %s %s" % (base, hand, t["kind"])


def as_cylinders(geoms, found, log=lambda s: None):
    """Replace each detected thread loop with a plain circle on its axis (external: the major diameter; internal: the
    minor diameter, the sizes CAD thread tools expect to find), so the threaded stretch becomes one cylinder face to
    put a modelled or cosmetic thread on. Returns a new list of outlines."""
    from shapely.geometry import Point, Polygon
    out = list(geoms)
    for t in found:
        r = (t["major"] if t["kind"] == "external" else t["minor"]) / 2
        circle = Point(t["centre"]).buffer(r, 128).exterior
        for i, pi, hi in t["loops"]:
            g = out[i]
            polys = [g] if g.geom_type == "Polygon" else list(g.geoms)
            p = polys[pi]
            if hi is None:
                polys[pi] = Polygon(circle.coords, [h.coords for h in p.interiors])
            else:
                holes = [h.coords for h in p.interiors]
                holes[hi] = circle.coords
                polys[pi] = Polygon(p.exterior.coords, holes)
            from shapely.ops import unary_union
            out[i] = unary_union(polys) if len(polys) > 1 else polys[0].buffer(0)
        log("Thread %d replaced by a plain cylinder of %.2f mm (%s diameter) from Z%.2f to Z%.2f, ready for a CAD "
            "thread tool" % (t["index"], 2 * r, "major" if t["kind"] == "external" else "minor", t["z0"], t["z1"]))
    return out
