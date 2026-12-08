# Required Notice: Copyright Matthew Armstrong (https://github.com/The-Dorkknight)
# Licensed under the PolyForm Noncommercial License 1.0.0. No warranty.
"""
cnc — CNC router G-code back to the part, by taking away from a block of stock everything the cutter swept.

The G-code says where the tip of the tool went, not how big the tool was (that lives in the CAM program), so the
cutter is a setting: diameter and shape (flat end mill, ball nose, V-bit with its angle). If the file's comments name
the tool (Fusion, Carbide Create, Vectric and others often do) that is used, and the log says so either way.

Two ways to the STEP:
  exact (2.5D)  a flat cutter that cuts at fixed depths (pockets, profiles, holes): at each depth the area the tool
                covered is the toolpath grown by the tool radius, cut from that depth up through the top. Round
                tool paths come out as true arcs and cylinders. Through-cuts free the part; with "keep the part"
                the frame round it is dropped.
  height map    anything else (ball nose, V-bit, 3D finishing moves): the stock as a grid of heights, carved by the
                tool's shape at every point along its path (cheap: one small array operation per step). The STL is
                that surface; the STEP is terraced from it at the cut depths, never deeper than the carving.
"""
from __future__ import annotations

import math
import os
import time

import numpy as np

from . import machine

MAX_CELLS = 4_000_000          # height map cells: 16 MB of float32, fine on an old laptop


def _auto_float(v):
    try:
        if v is None or str(v).strip().lower() in ("", "auto"):
            return None
        return float(v)
    except ValueError:
        return None


def resolve_tool(p, tp, log):
    """(diameter, shape, v-angle) from the settings, filled in from the file's comments where set to auto."""
    said = machine.tool_from_comments(tp)
    d = _auto_float(p.get("tool_d")) or 0.0
    shape = (p.get("tool") or "auto").lower()
    ang = float(p.get("v_angle") or 90.0)
    if d <= 0:
        if said.get("d"):
            d = said["d"]
            log("Tool diameter %.3f mm, from the file's comments (\"%s\")" % (d, said.get("said", "")))
        else:
            d = 3.175
            log("WARNING: the G-code does not say how big the cutter was, so %.3f mm (1/8 inch) is assumed. Set the "
                "tool diameter on the tab to the bit you used: every cut is grown by half of it." % d)
    elif said.get("d") and abs(said["d"] - d) > 0.01 * d:
        log("WARNING: the file's comments say the tool was %.3f mm (\"%s\"), but %.3f mm is set; using your setting"
            % (said["d"], said.get("said", ""), d))
    else:
        log("Tool diameter %.3f mm (your setting; the G-code itself does not record it)" % d)
    if shape == "auto":
        shape = said.get("shape") or "flat"
        log("Tool shape: %s%s" % (shape, " (from the comments)" if said.get("shape") else
                                  " (assumed; set it on the tab if it was a ball nose or V-bit)"))
    if shape == "vbit" and said.get("angle") and not p.get("v_angle"):
        ang = said["angle"]
    return d, shape, ang


def tool_profile(shape, R, ang, r):
    """Height of the cutter's edge above its tip at distance r from its axis (inf outside the cutter)."""
    r = np.asarray(r, float)
    out = np.full(r.shape, np.inf)
    inside = r <= R + 1e-9
    if shape == "ball":
        out[inside] = R - np.sqrt(np.maximum(R * R - r[inside] ** 2, 0.0))
    elif shape == "vbit":
        out[inside] = r[inside] / math.tan(math.radians(ang) / 2)
    else:
        out[inside] = 0.0
    return out


def stock_top(tp, cutting, p, log):
    t = _auto_float(p.get("stock_top"))
    if t is not None:
        return t
    z = np.r_[tp.seg[cutting, 2], tp.seg[cutting, 5]]
    if len(z) and z.min() < -0.01:
        log("Stock top taken as Z0 (the cuts go below it: the usual CAM set-up)")
        return 0.0
    t = float(z.max()) if len(z) else 0.0
    log("WARNING: no cut goes below Z0, so the stock top is taken as the highest cutting move, Z%.3f; set it on the "
        "tab if your Z0 was elsewhere" % t)
    return t


def levels_25d(tp, cutting, top, R, log):
    """{depth: [shapely geometry swept there]} if the cutting is 2.5D (fixed depths), else None."""
    from shapely.geometry import LineString, Point
    seg = tp.seg[cutting]
    if not len(seg):
        return {}
    below = (seg[:, 2] < top - 1e-3) | (seg[:, 5] < top - 1e-3)
    seg = seg[below]
    dz = np.abs(seg[:, 5] - seg[:, 2])
    dxy = np.hypot(seg[:, 3] - seg[:, 0], seg[:, 4] - seg[:, 1])
    flat = dz < 1e-3
    sloped = (~flat) & (dxy > 1e-3)
    if dxy.sum() > 0 and dxy[sloped].sum() > 0.15 * dxy.sum():
        log("%.0f %% of the cutting runs on a slope (3D moves): not a fixed-depth (2.5D) job" %
            (100 * dxy[sloped].sum() / dxy.sum()))
        return None
    if sloped.any():
        log("%d ramp move(s) (the tool entering on a slope) taken at their deepest point" % int(sloped.sum()))
    out = {}
    cur, cz = [], None
    for x0, y0, z0, x1, y1, z1 in seg:
        z = round(min(z0, z1), 3)
        if abs(z1 - z0) >= 1e-3 or cz is None or z != cz or (cur and (abs(cur[-1][0] - x0) > 1e-6 or
                                                                      abs(cur[-1][1] - y0) > 1e-6)):
            if cur:
                out.setdefault(cz, []).append(cur)
            cur, cz = [(x0, y0)], z
        cur.append((x1, y1))
    if cur:
        out.setdefault(cz, []).append(cur)
    if len(out) > 80:
        log("%d different cut depths: treated as 3D" % len(out))
        return None
    geo = {}
    for z, runs in out.items():
        g = []
        for r in runs:
            r = [q for k, q in enumerate(r) if k == 0 or q != r[k - 1]]
            g.append(LineString(r).buffer(R, quad_segs=16) if len(r) > 1 else Point(r[0]).buffer(R, quad_segs=16))
        geo[z] = g
    return geo


def carve(tp, cutting, top, bottom, R, shape, ang, cell, bounds, log, heartbeat):
    """The stock as a height map, carved by the cutter along every cutting move."""
    x0, y0, x1, y1 = bounds
    nx, ny = int(math.ceil((x1 - x0) / cell)) + 1, int(math.ceil((y1 - y0) / cell)) + 1
    H = np.full((ny, nx), top, np.float32)
    k = int(math.ceil(R / cell))
    oy, ox = np.mgrid[-k:k + 1, -k:k + 1]
    K = tool_profile(shape, R, ang, np.hypot(ox, oy) * cell).astype(np.float32)
    t0 = time.time()
    last = t0
    n = 0
    for sx0, sy0, sz0, sx1, sy1, sz1 in tp.seg[cutting]:
        if sz0 >= top and sz1 >= top:
            continue
        L = math.sqrt((sx1 - sx0) ** 2 + (sy1 - sy0) ** 2 + (sz1 - sz0) ** 2)
        m = max(1, int(math.ceil(L / (cell * 0.5))))
        for t in np.linspace(0.0, 1.0, m + 1):
            x, y, z = sx0 + (sx1 - sx0) * t, sy0 + (sy1 - sy0) * t, sz0 + (sz1 - sz0) * t
            ix, iy = int(round((x - x0) / cell)), int(round((y - y0) / cell))
            a, b, c, d = iy - k, iy + k + 1, ix - k, ix + k + 1
            ka, kb, kc, kd = 0, 2 * k + 1, 0, 2 * k + 1
            if a < 0:
                ka, a = -a, 0
            if c < 0:
                kc, c = -c, 0
            if b > ny:
                kb -= b - ny
                b = ny
            if d > nx:
                kd -= d - nx
                d = nx
            if a >= b or c >= d:
                continue
            sub = H[a:b, c:d]
            np.minimum(sub, z + K[ka:kb, kc:kd], out=sub)
            n += 1
        if time.time() - last > 5:
            last = time.time()
            heartbeat(n)
    np.maximum(H, bottom, out=H)
    log("Carved the stock along %d tool positions in %.1f s (grid %d x %d, %.3f mm)" % (n, time.time() - t0, nx, ny,
                                                                                       cell))
    return H


def mask_polys(mask, x0, y0, cell):
    """Shapely polygons (with holes) of the True cells of a grid."""
    import cv2
    from shapely.geometry import LineString, Point, Polygon
    from shapely.ops import unary_union
    m = np.ascontiguousarray(mask.astype(np.uint8))
    cs, hier = cv2.findContours(m, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
    if hier is None:
        return None
    hier = hier[0]
    polys = []
    for i, c in enumerate(cs):
        if hier[i][3] != -1:
            continue
        ext = c[:, 0, :] * cell + [x0, y0]
        holes = []
        j = hier[i][2]
        while j != -1:
            if len(cs[j]) >= 3:
                holes.append(cs[j][:, 0, :] * cell + [x0, y0])
            j = hier[j][0]
        pg = Polygon(ext, holes) if len(ext) >= 3 else None
        if pg is None or not pg.is_valid or pg.area < cell * cell:                 # a line or a dot one cell wide
            pg = (LineString(ext) if len(ext) > 1 else Point(ext[0])).buffer(cell / 2, join_style=2)
        else:
            pg = pg.buffer(cell / 2, join_style=2)                   # the contour runs through cell centres
        if pg.area > cell * cell:
            polys.append(pg)
    return unary_union(polys).simplify(cell * 0.6) if polys else None


def height_mesh(H, x0, y0, cell, bottom):
    """A closed triangle mesh of the carved block: the height map on top, walls round the edge, a flat bottom."""
    ny, nx = H.shape
    xs = x0 + np.arange(nx) * cell
    ys = y0 + np.arange(ny) * cell
    X, Y = np.meshgrid(xs, ys)
    top = np.c_[X.ravel(), Y.ravel(), H.ravel().astype(float)]
    idx = np.arange(nx * ny).reshape(ny, nx)
    a, b, c, d = idx[:-1, :-1].ravel(), idx[:-1, 1:].ravel(), idx[1:, 1:].ravel(), idx[1:, :-1].ravel()
    faces = [np.c_[a, b, c], np.c_[a, c, d]]
    ring = np.r_[idx[0, :], idx[1:, -1], idx[-1, -2::-1], idx[-2:0:-1, 0]]          # anticlockwise from below
    nb = len(top)
    bot = top[ring].copy()
    bot[:, 2] = bottom
    centre = np.array([[xs.mean(), ys.mean(), bottom]])
    verts = np.vstack([top, bot, centre])
    rb = nb + np.arange(len(ring))
    rn = np.roll(ring, -1)
    rbn = np.roll(rb, -1)
    faces.append(np.c_[ring, rb, rbn])                 # walls (outward: the ring runs anticlockwise from above)
    faces.append(np.c_[ring, rbn, rn])
    faces.append(np.c_[rbn, rb, np.full(len(rb), nb + len(ring))])                     # bottom fan (facing down)
    F = np.vstack(faces)
    from . import meshio
    if meshio.signed_volume(verts, F) < 0:
        F = F[:, ::-1]
    return verts, F


def run(job):
    from tostep.core.job import UserError
    from shapely.geometry import box
    from shapely.ops import unary_union
    from . import __version__, __build_date__, meshio, readers, rebuild, stepper
    p = job.params or {}
    t0 = time.time()
    job.log("Unslice %s (built %s), CNC mode — WORK IN PROGRESS" % (__version__, __build_date__))
    rep = machine.Report("cnc")
    try:
        lines, where = readers.open_lines(job.src, 0, job.log)
        found = machine.guess(lines)
        warn = machine.mismatch_warning(found, "cnc")
        if warn:
            job.log(warn)
            rep.notes.append(warn)
        lines, _ = readers.open_lines(job.src, 0, job.log)
        tp = machine.parse(lines, "cnc", log=job.log,
                           heartbeat=lambda n: job.log("Still working: %d lines read, %.0f s" % (n, time.time() - t0)))
    except readers.ReadError as e:
        raise UserError(str(e))
    cutting = ~tp.rapid & (tp.power > 0)
    if not cutting.any():
        raise UserError("No cutting moves found (G1/G2/G3 with the spindle on)." + (" " + warn if warn else ""))
    job.log("%d moves, %d cutting, %d arcs%s" % (len(tp.seg), int(cutting.sum()), tp.stats.get("arcs", 0),
                                                ", inches converted to mm" if tp.inch else ""))
    d, shape, ang = resolve_tool(p, tp, job.log)
    R = d / 2
    top = stock_top(tp, cutting, p, job.log)
    zc = np.r_[tp.seg[cutting, 2], tp.seg[cutting, 5]]
    deepest = float(zc.min())
    if deepest >= top - 1e-3:
        raise UserError("No move cuts below the stock top (Z%.3f): set the stock top on the tab" % top)
    th = _auto_float(p.get("stock_thickness"))
    if th is None:
        th = top - deepest
        job.log("Stock thickness taken as the deepest cut, %.3f mm (so the deepest cuts go through). Set it on the "
                "tab if your stock was thicker." % th)
    bottom = top - th
    margin = float(p.get("stock_margin") if p.get("stock_margin") is not None else 2.0)
    cx = np.r_[tp.seg[cutting, 0], tp.seg[cutting, 3]]
    cy = np.r_[tp.seg[cutting, 1], tp.seg[cutting, 4]]
    sx0, sy0, sx1, sy1 = cx.min() - R - margin, cy.min() - R - margin, cx.max() + R + margin, cy.max() + R + margin
    _x = _auto_float(p.get("stock_x"))
    _y = _auto_float(p.get("stock_y"))
    if _x and _y:
        sx0, sy0, sx1, sy1 = 0.0, 0.0, _x, _y
        job.log("Stock %g x %g mm from X0 Y0 (your setting)" % (_x, _y))
    stock = [sx0, sy0, sx1, sy1]
    job.log("Stock: %.1f x %.1f x %.2f mm, top at Z%.3f" % (sx1 - sx0, sy1 - sy0, th, top))
    job.progress(0.2)
    keep_inner = (p.get("keep") or "part") == "part"
    from . import extras_base
    base = extras_base(job)
    no_step = bool(p.get("no_step"))
    geo = levels_25d(tp, cutting, top, R, job.log) if shape == "flat" and not no_step else None
    spec = {"base": {"wkt": box(sx0, sy0, sx1, sy1).wkt, "z0": bottom, "h": th}, "out": job.out,
            "stl_out": base + ".stl", "keep_inner": keep_inner, "stock": stock, "tol": 0.01}
    if geo is not None:
        route = "exact"
        job.log("2.5D job: %d depth(s) (%s), flat cutter: each depth's swept area is an extrude-cut" % (
            len(geo), ", ".join("Z%.2f" % z for z in sorted(geo, reverse=True)[:8]) + (" ..." if len(geo) > 8 else "")))
        cuts, regions = [], {}
        for z in sorted(geo, reverse=True):
            reg = unary_union(geo[z]).intersection(box(sx0, sy0, sx1, sy1)).simplify(0.002)
            if reg.is_empty:
                continue
            regions[z] = reg
            z0 = max(z, bottom) if z > bottom + 1e-3 else bottom - 0.5
            cuts.append({"wkt": reg.wkt, "z0": z0, "h": top + 1.0 - z0,
                         "what": "through" if z <= bottom + 1e-3 else "depth Z%.3f" % z})
        spec["cuts"] = cuts
        removed, zs = 0.0, sorted(regions, reverse=True)       # expected volume, band by band
        prev = top
        for k, z in enumerate(zs):
            zz = max(z, bottom)
            removed += unary_union([regions[j] for j in zs[k:]]).area * (prev - zz)
            prev = zz
        expected = (sx1 - sx0) * (sy1 - sy0) * th - removed
    else:
        route = "height map"
        cell = _auto_float(p.get("resolution")) or max(0.05, min(0.2, R / 6))
        while ((sx1 - sx0) / cell + 1) * ((sy1 - sy0) / cell + 1) > MAX_CELLS:
            cell *= 1.25
        job.log("Height map route (%s cutter%s): grid %.3f mm" % (
            shape, ", %g degrees" % ang if shape == "vbit" else "", cell))
        H = carve(tp, cutting, top, bottom, R, shape, ang, cell, stock, job.log,
                  lambda n: job.log("Still working: carving, %d tool positions, %.0f s" % (n, time.time() - t0)))
        job.progress(0.5)
        zcut = sorted({round(z, 2) for z in zc if z < top - 1e-3 and z > bottom + 1e-3}, reverse=True)
        if len(zcut) > 24 or shape != "flat":           # sloped walls (ball, V-bit, 3D moves): even terraces
            step = max(0.1, (top - max(deepest, bottom)) / 20.0)
            zcut = [round(float(z), 3) for z in np.arange(top - step, max(deepest, bottom) + 1e-6, -step)][:24]
            job.log("Terraces every %.2f mm for the STEP (sloped cutting: the STL is the true shape)" % step)
        # the material as slabs between terrace heights; a cell is cut in a slab only where the tool went at least
        # down to the slab's bottom, so the terraces never cut deeper than the tool did (0.3.0: 39 overlapping cuts
        # through the spline fitter ran a 110 mm dome out of memory; stacked straight-edged slabs fuse like layers)
        stock_box = box(sx0, sy0, sx1, sy1)
        bounds_z = [top] + zcut + [bottom]
        slabs = []
        for hi_z, lo_z in zip(bounds_z[:-1], bounds_z[1:]) if not no_step else []:
            if hi_z - lo_z < 1e-3:
                continue
            reg = mask_polys(H <= lo_z + 1e-3, sx0, sy0, cell)
            mat = stock_box if reg is None else stock_box.difference(reg)
            mat = mat.buffer(0)
            if mat.is_empty or mat.area < cell * cell:
                continue
            slabs.append({"wkt": mat.wkt, "z0": lo_z, "h": hi_z - lo_z})
        spec["slabs"] = slabs
        cuts = slabs
        spec["cuts"] = []
        spec.pop("stl_out")
        ds = 1
        while (H.shape[0] // ds) * (H.shape[1] // ds) > 600_000:
            ds += 1
        Hs = H if ds == 1 else H[: H.shape[0] // ds * ds, : H.shape[1] // ds * ds].reshape(
            H.shape[0] // ds, ds, H.shape[1] // ds, ds).min(axis=(1, 3))
        v, f = height_mesh(Hs, sx0, sy0, cell * ds, bottom)
        target = int(p.get("faces") or 100000)
        if target and len(f) > target:
            v, f = rebuild._thin(v, f, target, True, job.log)
        meshio.write_stl(base + ".stl", v, f)
        expected = float(np.sum(H - bottom) * cell * cell)
        rep.notes.append("Height-map route: the STL is the carved surface; the STEP is %d terraced slab(s) from it and "
                         "never cuts deeper than the tool did." % len(slabs))
        job.log("STL of the carved surface: %d triangles%s" % (len(f), ", closed" if meshio.closed_check(v, f) else
                                                               ", NOT closed"))
    job.progress(0.6)
    if no_step:                                   # standalone app or browser page without the STEP engine
        rep.add("CNC (height map): tool %.3f mm %s%s; stock %.1f x %.1f x %.2f mm" % (
            d, shape, " %g deg" % ang if shape == "vbit" else "", sx1 - sx0, sy1 - sy0, th))
        rep.files = [os.path.basename(base + ".stl")]
        rep.notes.append("No STEP engine here: the carved STL is the result (run inside the Twoo STEP CAD Toolbox for "
                         "a STEP).")
        job.log("No STEP engine here: the carved STL is the result. Done in %.1f s" % (time.time() - t0))
        job.progress(1.0)
        return rep
    job.log("Building the STEP: %s" % ("%d terraced slab(s)" % len(spec["slabs"]) if spec.get("slabs") else
                                        "%d cut(s) from the stock" % len(spec["cuts"])))
    ok, msg = stepper.convert_machined(spec, log=job.log, progress=lambda f_: job.progress(0.6 + 0.4 * f_))
    if not ok:
        raise UserError("The STEP could not be built: %s" % msg)
    f = dict(stepper.LAST_FACTS)
    rep.add("CNC (%s): tool %.3f mm %s%s; stock %.1f x %.1f x %.2f mm" % (
        route, d, shape, " %g deg" % ang if shape == "vbit" else "", sx1 - sx0, sy1 - sy0, th))
    rep.add("STEP: %s" % msg)
    if route == "exact" and not f.get("dropped") and expected > 0:
        dv = 100.0 * (float(f.get("volume", 0)) - expected) / expected
        rep.add("Volume %.1f mm3 against %.1f mm3 from the swept areas (%+.2f %%)" % (f["volume"], expected, dv))
    rep.files = [os.path.basename(job.out), os.path.basename(base + ".stl")]
    rep.notes.append("The cutter size and shape are settings (%.3f mm %s): the G-code only records where the tip went."
                     % (d, shape))
    job.log("Done in %.1f s" % (time.time() - t0))
    job.progress(1.0)
    return rep
