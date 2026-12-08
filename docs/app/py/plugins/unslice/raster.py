# Required Notice: Copyright Matthew Armstrong (https://github.com/The-Dorkknight)
# Licensed under the PolyForm Noncommercial License 1.0.0. No warranty.
"""
raster — turn each printed layer back into the area the part covered at that height.

How a layer is rebuilt ("walls", used whenever the slicer labelled its moves):
  * the outer walls of a layer are closed loops; their centre lines, filled with the even-odd rule, give
    the part's cross-section with its holes (a hole's outer wall is a loop inside the part's loop);
  * every wall is then drawn as a line as wide as it was printed, which moves each edge out by half a
    line width: that is where the slicer took the model's surface to be;
  * infill, top and bottom skin are inside the walls, so they are not needed; supports, skirts, brims and
    prime towers are left out unless asked for.

When the moves carry no labels ("everything"), every extrusion is drawn as a line and gaps between
lines that are smaller than `fill_holes` mm² are filled; a first-layer island that nothing stands on
is taken for a skirt or a purge line and dropped. That is a guess, and the report says so.

Every layer is drawn on a fine grid (SS x SS sub-pixels per cell) and averaged down, so each cell knows
how much of it is covered (0 ... 1). That fraction is what the surface is extracted from (mtet.py):
edges land between cells, not on them, so a 0.25 mm grid still places walls to a few hundredths.
"""
from __future__ import annotations

import math

import numpy as np

from . import gcode as G

SS = 4                     # sub-pixels per grid cell, each way
SHIFT = 4                  # OpenCV's fixed-point bits for sub-pixel coordinates


class Grid:
    def __init__(self, x0, y0, px, nx, ny):
        self.x0, self.y0, self.px, self.nx, self.ny = x0, y0, px, nx, ny

    def xs(self):
        return self.x0 + (np.arange(self.nx) + 0.5) * self.px

    def ys(self):
        return self.y0 + (np.arange(self.ny) + 0.5) * self.px


def wanted(parsed, opts):
    """The categories that make up the part, given the options."""
    cats = set(G.MODEL)
    if not parsed.types_present:
        cats.add(G.UNKNOWN)
    if opts.get("include_support"):
        cats.add(G.SUPPORT)
    if opts.get("include_brim"):
        cats.add(G.SKIRT)
    return cats


def select(parsed, opts, log=lambda s: None, cats=None):
    """Per layer: the paths that belong to the part, with their widths worked out. Layers with none are dropped.
    `cats` picks other kinds of line instead (the support / adhesion bodies of bodies.py)."""
    body = cats is not None
    cats = set(cats) if body else wanted(parsed, opts)
    obj = (opts.get("object") or "").strip().lower()
    fil_area = math.pi * (parsed.filament_d / 2) ** 2
    vol = parsed.stats.get("volumetric", False)
    out = []
    dropped = {}
    for L in parsed.layers:
        keep = []
        for p in L.paths:
            if p.cat not in cats:
                dropped[p.cat] = dropped.get(p.cat, 0) + p.length
                continue
            if obj and obj not in (p.obj or "").lower():
                continue
            keep.append(p)
        if keep:
            out.append(G.Layer(L.z, L.h, keep))
    if dropped and not body:
        nice = {G.SUPPORT: "support", G.SKIRT: "skirt/brim", G.TOWER: "prime/wipe tower", G.IGNORE: "custom/start code",
                G.UNKNOWN: "unlabelled"}
        log("Left out: " + ", ".join("%s (%.0f mm of line)" % (nice.get(k, k), v) for k, v in sorted(dropped.items())
                                     if v > 0.5))
    # layer heights again, now that support-only layers are gone
    prev = None
    for L in out:
        lh = [p.label_h for p in L.paths if p.label_h > 0]
        if prev is not None:
            h = L.z - prev
            if lh and h > 1.5 * max(lh):
                h = max(lh)
            L.h = min(max(h, 0.02), 2.0)
        prev = L.z
        for p in L.paths:                 # widths from filament used need the layer's real height
            p.w = G.estimate_width(p, L.h, fil_area, vol)
    # A height worked out from the layer below can be wrong (a purge line printed at its own height makes the
    # next layer look half as tall, so its lines look twice as wide). Lines of one print are about the same
    # width, so a layer whose worked-out lines are far wider than the print's typical line is brought back.
    est = [(L, [p for p in L.paths if not p.width]) for L in out]
    allw = [p.w for _, ps in est for p in ps]
    if len(allw) > 20:
        typ = float(np.median(allw))
        fixed = 0
        for L, ps in est:
            if ps:
                med = float(np.median([p.w for p in ps]))
                if med > 1.35 * typ:
                    for p in ps:
                        p.w *= typ / med
                    fixed += 1
        if fixed:
            log("%d layer(s) had line widths far above the print's typical %.2f mm (a misleading layer height); "
                "they were brought back" % (fixed, typ))
    return out


def chain(paths, tol):
    """Join pieces of outer wall end to end (PrusaSlicer and Orca break a loop where it overhangs, and a
    loop's end is clipped short of its start). Returns [(points Nx2, closed?)]."""
    pieces = [p.points() for p in paths if len(p.xy) >= 4]
    loops = []
    used = [False] * len(pieces)
    starts = np.array([pc[0] for pc in pieces]) if pieces else np.zeros((0, 2))
    ends = np.array([pc[-1] for pc in pieces]) if pieces else np.zeros((0, 2))
    for i in range(len(pieces)):
        if used[i]:
            continue
        used[i] = True
        cur = [pieces[i]]
        head, tail = pieces[i][0], pieces[i][-1]
        for _ in range(len(pieces)):
            if np.hypot(*(tail - head)) <= tol and sum(len(c) for c in cur) > 3:
                break
            free = [k for k in range(len(pieces)) if not used[k]]
            if not free:
                break
            fs = starts[free]
            fe = ends[free]
            ds = np.hypot(*(fs - tail).T)
            de = np.hypot(*(fe - tail).T)
            a, b = int(np.argmin(ds)), int(np.argmin(de))
            if min(ds[a], de[b]) > tol:
                break
            if ds[a] <= de[b]:
                k = free[a]
                nxt = pieces[k]
            else:
                k = free[b]
                nxt = pieces[k][::-1]
            used[k] = True
            cur.append(nxt)
            tail = nxt[-1]
        pts = np.vstack(cur)
        gap = float(np.hypot(*(pts[-1] - pts[0])))
        length = float(np.sum(np.hypot(*np.diff(pts, axis=0).T))) if len(pts) > 1 else 0.0
        closed = gap <= tol or (length > 0 and gap < 0.1 * length and len(pts) > 3)
        loops.append((pts, closed))
    return loops


def choose_grid(layers, resolution=0.0, max_cells=2_500_000, max_tris=1_500_000, log=lambda s: None):
    """The grid: bounding box of everything drawn, a margin, and a cell size small enough to keep the
    walls (half a line width by default) but not so small the job outgrows a modest computer."""
    lo = np.array([np.inf, np.inf])
    hi = -lo
    widths, perim, area_z = [], 0.0, 0.0
    for L in layers:
        for p in L.paths:
            pts = p.points()
            lo = np.minimum(lo, pts.min(0) - p.w)
            hi = np.maximum(hi, pts.max(0) + p.w)
            if p.cat == G.OUTER:
                perim += p.length * L.h
                widths.append(p.w)
            elif p.cat in (G.WALL, G.UNKNOWN):
                widths.append(p.w)
    if not np.all(np.isfinite(lo)):
        raise ValueError("there is nothing to rebuild: no extrusion of the part was found")
    size = hi - lo
    wmed = float(np.median(widths)) if widths else 0.4
    surface = perim + 1.4 * size[0] * size[1] if perim else 1.4 * (size[0] * size[1]) + 2 * (size[0] + size[1]) * (
        layers[-1].z - layers[0].z + layers[0].h)
    # marching tetrahedra makes about 12 triangles per grid cell of surface (measured on the test parts and a
    # 120 x 80 x 40 mm block), so the triangle limit sets the smallest cell
    TRIS_PER_CELL = 12
    if resolution and resolution > 0:
        px = float(resolution)
        why = "as asked"
    else:
        px = max(0.1, wmed / 2)
        why = "half the line width"
    need = max(math.sqrt(size[0] * size[1] / max_cells), math.sqrt(TRIS_PER_CELL * surface / max_tris))
    if px < need:
        px = need
        why = "coarsened so the job fits a modest computer"
    px = round(px, 4)
    margin = 2 * px
    nx = int(math.ceil((size[0] + 2 * margin) / px)) + 1
    ny = int(math.ceil((size[1] + 2 * margin) / px)) + 1
    grid = Grid(lo[0] - margin, lo[1] - margin, px, nx, ny)
    log("Grid: %d x %d cells of %.3f mm (%s); part about %.1f x %.1f mm, typical line %.2f mm; about %.1f million "
        "triangles expected" % (nx, ny, px, why, size[0], size[1], wmed, TRIS_PER_CELL * surface / px ** 2 / 1e6))
    return grid


def _ipts(pts, grid, ox, oy):
    """mm -> fixed-point sub-pixel coordinates of a crop whose corner is cell (ox, oy)."""
    sub = grid.px / SS
    q = ((pts - [grid.x0 + ox * grid.px, grid.y0 + oy * grid.px]) / sub * (1 << SHIFT))
    return np.round(q).astype(np.int32).reshape(-1, 1, 2)


def layer_mask(L, grid, method, fill_holes=50.0):
    """The covered area of one layer on the sub-pixel grid, cropped to the layer: (mask, ox, oy, note)."""
    lo = np.array([np.inf, np.inf])
    hi = -lo
    for p in L.paths:
        pts = p.points()
        lo = np.minimum(lo, pts.min(0) - p.w)
        hi = np.maximum(hi, pts.max(0) + p.w)
    ox = max(0, int((lo[0] - grid.x0) / grid.px) - 2)
    oy = max(0, int((lo[1] - grid.y0) / grid.px) - 2)
    ex = min(grid.nx, int(math.ceil((hi[0] - grid.x0) / grid.px)) + 2)
    ey = min(grid.ny, int(math.ceil((hi[1] - grid.y0) / grid.px)) + 2)
    w, h = ex - ox, ey - oy
    mask = np.zeros((h * SS, w * SS), np.uint8)
    sub = grid.px / SS
    outer = [p for p in L.paths if p.cat == G.OUTER]
    walls = [p for p in L.paths if p.cat in (G.OUTER, G.WALL)]
    use_walls = method == "walls" or (method == "auto" and outer)
    note = ""
    if use_walls and outer:
        tol = max(1.5 * float(np.median([p.w for p in outer])), 0.5)
        loops = chain(outer, tol)
        closed = [lp for lp, c in loops if c and len(lp) >= 3]
        if closed:
            cv2().fillPoly(mask, [_ipts(lp, grid, ox, oy) for lp in closed], 255, cv2().LINE_8, SHIFT)
        _draw(mask, walls, grid, ox, oy, sub)
        extra = [p for p in L.paths if p.cat in (G.SUPPORT, G.SKIRT)]
        _draw(mask, extra, grid, ox, oy, sub)
        if not closed:
            note = "open"
    else:
        _draw(mask, L.paths, grid, ox, oy, sub)
        _fill_small_holes(mask, fill_holes / (sub * sub))
        note = "guessed"
    return mask, ox, oy, note


def _draw(mask, paths, grid, ox, oy, sub):
    by_t = {}
    for p in paths:
        t = max(1, int(round(p.w / sub)))
        by_t.setdefault(t, []).append(_ipts(p.points(), grid, ox, oy))
    for t, polys in by_t.items():
        cv2().polylines(mask, polys, False, 255, t, cv2().LINE_8, SHIFT)


def _fill_small_holes(mask, max_area_px):
    c = cv2()
    contours, hier = c.findContours(mask, c.RETR_CCOMP, c.CHAIN_APPROX_SIMPLE)
    if hier is None:
        return
    small = [cn for cn, hh in zip(contours, hier[0]) if hh[3] != -1 and c.contourArea(cn) < max_area_px]
    if small:
        c.drawContours(mask, small, -1, 255, -1)


def coverage(mask, grid, ox, oy):
    """Sub-pixel mask -> covered fraction per cell, placed in a full-size field (cells outside: 0)."""
    h, w = mask.shape[0] // SS, mask.shape[1] // SS
    small = mask.reshape(h, SS, w, SS).mean(axis=(1, 3), dtype=np.float32) / 255.0
    full = np.zeros((grid.ny, grid.nx), np.float32)
    full[oy:oy + h, ox:ox + w] = small
    return full


def drop_isolated(cov, neighbours):
    """Islands of one layer that no layer within two above or below touches: a skirt, a purge line, a
    stray blob. Real features always rest on, or carry, the layers next to them. Returns (cov, dropped)."""
    c = cv2()
    a = (cov > 0.5).astype(np.uint8)
    n, lab = c.connectedComponents(a, connectivity=8)
    if n <= 1 or not neighbours:
        return cov, 0
    near = np.zeros(cov.shape, bool)
    for nb in neighbours:
        near |= nb > 0.5
    near = c.dilate(near.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
    keep = np.zeros(n, bool)
    keep[np.unique(lab[near & (lab > 0)])] = True
    keep[0] = True
    gone = int(n - keep.sum())
    if gone:
        bad = ~keep[lab]
        bad = c.dilate(bad.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0   # and the thin rim around it
        cov = np.where(bad & ~(lab > 0) | (bad & ~keep[lab]), 0.0, cov).astype(np.float32)
    return cov, gone


_CV = None


def cv2():
    global _CV
    if _CV is None:
        import cv2 as _c
        _CV = _c
    return _CV
