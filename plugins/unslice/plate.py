# Required Notice: Copyright Matthew Armstrong (https://github.com/The-Dorkknight)
# Licensed under the PolyForm Noncommercial License 1.0.0. No warranty.
"""
plate — choose which parts of a plate to rebuild, before anything is rebuilt (0.3.1).

The toolbox (0.12.4) lists the separate bodies of a mesh or CAD file and leaves the unticked ones out of the input
file. Unslice does the same for a sliced file, with its own idea of "a body":

  * the slicer labelled its objects (Bambu Studio, PrusaSlicer, OrcaSlicer, Cura, Klipper's EXCLUDE_OBJECT): one body
    per object;
  * otherwise, one body per separate footprint on the bed: every extrusion move is drawn onto a coarse grid seen from
    above, and pieces that touch nowhere are separate bodies (parts that touch are one body).

Listing reads the moves once (no grid, no surface, no STEP): the cost of reading the file plus one pass over the
moves. Leaving bodies out drops their moves before the rebuild starts, so every route (layers, surface, STL only)
simply gets less to do. Numbering is the toolbox's: by the corner of each body's box, left to right, then front to back,
then bottom to top, so "body 3" is the same body each time the same file is listed with the same options.

    find(layers)                          -> [Body], numbered
    describe(layers, preview=True)        -> {"count", "bodies": [rows for the page], "how"}
    apply(layers, exclude, expect, log)   -> layers without the excluded bodies (ValueError with a sentence)
"""
from __future__ import annotations

import base64
import math

import numpy as np

MAX_BODIES = 400          # as the toolbox: past this a list is no use to a person
MAX_PREVIEW = 2500        # triangles per little picture
WALLS = ("wall-outer", "wall-inner", "wall", "outer", "perimeter")


def _xy(p):
    """A path's points as two float64 arrays (the parser keeps them as a compact array.array)."""
    a = np.asarray(p.xy, dtype=np.float64)
    return a[0::2], a[1::2]


class Body:
    def __init__(self, key, name):
        self.key = key
        self.name = name
        self.paths = []
        self.lo = np.array([np.inf] * 3)
        self.hi = np.array([-np.inf] * 3)

    def add(self, p, z0, z1):
        self.paths.append(p)
        x, y = _xy(p)
        self.lo = np.minimum(self.lo, (float(x.min()), float(y.min()), z0))
        self.hi = np.maximum(self.hi, (float(x.max()), float(y.max()), z1))


def _labelled(layers):
    names = {p.obj for L in layers for p in L.paths}
    named = {n for n in names if n}
    if len(named) < 2:
        return None
    n_un = sum(1 for L in layers for p in L.paths if not p.obj)
    n_all = sum(len(L.paths) for L in layers)
    if n_un > 0.05 * n_all:          # much drawn outside every object: labels are not the whole story
        return None
    return sorted(named)


def _footprints(layers, log):
    """A label per path: separate pieces of the plate seen from above (touching pieces are one)."""
    from scipy import ndimage
    paths = [p for L in layers for p in L.paths]
    pts = [_xy(p) for p in paths]
    xs = np.concatenate([a for a, _b in pts])
    ys = np.concatenate([b for _a, b in pts])
    x0, y0, x1, y1 = float(xs.min()), float(ys.min()), float(xs.max()), float(ys.max())
    cell = 0.5
    while (x1 - x0) / cell * (y1 - y0) / cell > 4_000_000:
        cell *= 1.5
    nx, ny = int((x1 - x0) / cell) + 3, int((y1 - y0) / cell) + 3
    grid = np.zeros((ny, nx), bool)

    def cells(xy):
        x, y = xy
        if len(x) > 1:
            d = np.hypot(np.diff(x), np.diff(y))
            k = np.maximum(1, np.ceil(d / (cell * 0.5))).astype(int)
            t = np.concatenate([np.arange(n) / n for n in k] + [[1.0]])
            i = np.concatenate([np.full(n, j) for j, n in enumerate(k)] + [[len(x) - 2]])
            px = x[i] + (x[i + 1] - x[i]) * t
            py = y[i] + (y[i + 1] - y[i]) * t
        else:
            px, py = x, y
        return ((py - y0) / cell + 1).astype(int), ((px - x0) / cell + 1).astype(int)
    hits = []
    for xy in pts:
        r, c = cells(xy)
        grid[r, c] = True
        hits.append((r, c))
    lab, n = ndimage.label(ndimage.binary_dilation(grid, iterations=1))
    out = {}
    for p, (r, c) in zip(paths, hits):
        v = lab[r, c]
        v = v[v > 0]
        out[id(p)] = int(np.bincount(v).argmax()) if len(v) else 0
    return out, n


def find(layers, log=lambda s: None):
    """[Body] in the toolbox's order, and how they were found ('objects' or 'footprints')."""
    named = _labelled(layers)
    bodies = {}
    if named:
        how = "objects"
        for L in layers:
            z0, z1 = L.z - L.h, L.z
            for p in L.paths:
                if not p.obj:
                    continue
                b = bodies.get(p.obj) or bodies.setdefault(p.obj, Body(p.obj, p.obj))
                b.add(p, z0, z1)
    else:
        how = "footprints"
        lab, _n = _footprints(layers, log)
        for L in layers:
            z0, z1 = L.z - L.h, L.z
            for p in L.paths:
                k = lab.get(id(p), 0)
                b = bodies.get(k) or bodies.setdefault(k, Body(k, ""))
                b.add(p, z0, z1)
    out = sorted(bodies.values(), key=lambda b: (tuple(round(float(v), 3) for v in b.lo),
                                                 tuple(round(float(v), 3) for v in b.hi)))
    return out, how


def _thumb(b):
    """Triangles for a small picture: the outer walls of about 24 layers as thin upright ribbons, thinned evenly along
    each wall (not at random) so the outline stays clean."""
    zs = sorted({round(float(p.z), 4) for p in b.paths})
    step = max(1, len(zs) // 24)
    keep = set(zs[::step])
    walls = [p for p in b.paths if round(float(p.z), 4) in keep and p.cat and "outer" in p.cat]
    if not walls:
        walls = [p for p in b.paths if round(float(p.z), 4) in keep and (not p.cat or any(w in p.cat for w in WALLS))]
    if not walls:
        walls = [p for p in b.paths if round(float(p.z), 4) in keep]
    segs = sum(max(len(p.xy) // 2 - 1, 0) for p in walls)
    stride = max(1, int(math.ceil(segs * 2 / (MAX_PREVIEW - 50))))
    tris = []
    for p in walls:
        x, y = _xy(p)
        idx = np.unique(np.r_[np.arange(0, len(x), stride), len(x) - 1])
        x, y, z = x[idx], y[idx], float(p.z)
        h = max(float(p.label_h) or 0.0, 0.2) * step * 0.8
        for i in range(len(x) - 1):
            a0, a1 = (x[i], y[i], z - h), (x[i], y[i], z)
            b0, b1 = (x[i + 1], y[i + 1], z - h), (x[i + 1], y[i + 1], z)
            tris.append((a0, b0, b1))
            tris.append((a0, b1, a1))
    T = np.asarray(tris, np.float32).reshape(-1, 3, 3)[: MAX_PREVIEW]
    return base64.b64encode(np.ascontiguousarray(T).tobytes()).decode("ascii")


def describe(layers, filament_d=1.75, preview=True, log=lambda s: None):
    bodies, how = find(layers, log)
    if len(bodies) > MAX_BODIES:
        raise ValueError("This plate has %d separate bodies, too many to choose between one by one. Rebuild it whole."
                         % len(bodies))
    area = math.pi * (filament_d / 2) ** 2
    rows = []
    for n, b in enumerate(bodies, 1):
        plastic = sum(float(p.e) for p in b.paths) * area
        r = {"n": n, "name": b.name, "size": [round(float(v), 3) for v in (b.hi - b.lo)],
             "origin": [round(float(v), 3) for v in b.lo], "plastic": round(plastic, 1),
             "runs": len(b.paths), "layers": len({round(float(p.z), 4) for p in b.paths})}
        if preview:
            r["tris"] = _thumb(b)
        rows.append(r)
    return {"count": len(bodies), "how": how, "bodies": rows}


def parse_list(text):
    """'2, 5 7' -> [2, 5, 7]; '' -> []."""
    out = []
    for tok in str(text or "").replace(";", ",").replace(" ", ",").split(","):
        tok = tok.strip()
        if tok:
            try:
                out.append(int(float(tok)))
            except ValueError:
                raise ValueError("'%s' in the list of bodies to leave out is not a body number" % tok)
    return sorted(set(out))


def apply(layers, exclude, expect=None, log=lambda s: None):
    """The layers without the excluded bodies' moves. Refuses (with a sentence) a list made for another file or other
    options, a number that does not exist, and leaving everything out."""
    exclude = parse_list(exclude) if not isinstance(exclude, (list, tuple)) else sorted({int(x) for x in exclude})
    if not exclude:
        return layers
    bodies, how = find(layers, log)
    total = len(bodies)
    if expect and int(expect) != total:
        raise ValueError("the plate has %d bodies now but had %d when you listed them (a different file, plate or "
                         "support/brim setting?), so the list is out of date. List the bodies again." % (total, int(expect)))
    if any(x < 1 or x > total for x in exclude):
        raise ValueError("a body number in the list does not exist on this plate (it has %d). List the bodies again."
                         % total)
    if len(exclude) >= total:
        raise ValueError("every body is left out, so there is nothing to rebuild. Keep at least one.")
    drop = {id(p) for n in exclude for p in bodies[n - 1].paths}
    names = [bodies[n - 1].name for n in exclude if bodies[n - 1].name]
    out = []
    for L in layers:
        kept = [p for p in L.paths if id(p) not in drop]
        if kept:
            L.paths = kept
            out.append(L)
    log("Left out %d of %d bodies (%s%s, found by %s) before rebuilding" % (
        len(exclude), total, ", ".join("body %d" % n for n in exclude[:12]) + (" ..." if len(exclude) > 12 else ""),
        (": " + ", ".join(names[:6])) if names else "", "the slicer's object labels" if how == "objects"
        else "their separate footprints on the bed"))
    return out


def run_list(job):
    """The unslice_bodies plug-in: list the bodies of a sliced file as JSON (the page draws the pictures)."""
    import json
    import time
    from tostep.core.job import UserError
    from . import __version__, rebuild, readers
    t0 = time.time()
    p = dict(job.params or {})
    for k in ("skip_bodies", "skip_bodies_of", "task", "machine", "stl_only"):
        p.pop(k, None)
    job.log("Unslice %s: listing the bodies (no rebuild)" % __version__)
    try:
        from . import _opts
        parsed, layers = rebuild.read_layers(job.src, _opts(p), job.log, lambda f: job.progress(0.8 * f))
        info = describe(layers, float(parsed.filament_d or p.get("filament") or 1.75), log=job.log)
    except readers.ReadError as e:
        raise UserError(str(e))
    except ValueError as e:
        raise UserError(str(e))
    info["file"] = p.get("file_id", "")
    with open(job.out, "w", encoding="utf-8") as fh:
        json.dump(info, fh)
    job.log("%d bod%s (%s), %.1f s" % (info["count"], "y" if info["count"] == 1 else "ies",
                                      "the slicer's objects" if info["how"] == "objects" else "separate footprints",
                                      time.time() - t0))
    for r in info["bodies"][:40]:
        job.log("  body %d%s: %.1f x %.1f x %.1f mm, about %.1f cm3 of plastic" % (
            r["n"], " (%s)" % r["name"] if r["name"] else "", r["size"][0], r["size"][1], r["size"][2],
            r["plastic"] / 1000))
    job.progress(1.0)

    class _R:
        def summary(self):
            return "%d bodies listed" % info["count"]
    return _R()
