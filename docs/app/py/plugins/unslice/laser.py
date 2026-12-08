# Required Notice: Copyright Matthew Armstrong (https://github.com/The-Dorkknight)
# Licensed under the PolyForm Noncommercial License 1.0.0. No warranty.
"""
laser — laser-cutter G-code back to the part: a DXF and SVG drawing, and a STEP of the sheet part at the thickness
you give.

Where the beam burned (G1/G2/G3 with the laser on and some power) is joined into paths. A path that comes back to
where it started is a cut; the part is the area inside the cuts (holes are cuts inside cuts), less half the kerf on
each side of every cut, because the beam takes that much with it. Open paths and weak closed paths (low power, or
fast) are engraving: grown by half the kerf, and where they are raster lines (rows close together) the gaps between
rows are closed, so a filled engraving comes back as an area. In the STEP the engraving is a shallow cut into the top.
"""
from __future__ import annotations

import math
import os
import time

import numpy as np

from . import machine


def classify(tp, kerf, cuts="auto", log=lambda s: None):
    """(cut loops, engraving lines, raster spacing or None) from the burning moves."""
    burn = (tp.power > 0.005) & ~tp.rapid
    ch = machine.chains(tp, burn)
    loops, opens = [], []
    close_tol = max(0.05, kerf / 2)
    for pts, p, f in ch:
        length = float(np.sum(np.hypot(*np.diff(pts, axis=0).T)))
        energy = p / f if f > 0 else p
        if len(pts) >= 4 and length > 1.0 and math.hypot(*(pts[0] - pts[-1])) <= close_tol:
            loops.append({"pts": pts, "energy": energy, "len": length})
        else:
            opens.append(pts)
    # the same loop burned again is another pass: more energy, not another hole
    seen = {}
    for L in loops:
        lo, hi = L["pts"].min(0), L["pts"].max(0)
        key = tuple(np.round(np.r_[lo, hi] / 0.05).astype(int)) + (int(round(L["len"] / 0.1)),)
        if key in seen:
            seen[key]["energy"] += L["energy"]
            seen[key]["passes"] += 1
        else:
            L["passes"] = 1
            seen[key] = L
    loops = list(seen.values())
    if cuts == "none":
        cut, weak = [], loops
    elif cuts == "all" or not loops:
        cut, weak = loops, []
    else:
        top = max(L["energy"] for L in loops)
        cut = [L for L in loops if L["energy"] >= 0.5 * top]
        weak = [L for L in loops if L["energy"] < 0.5 * top]
    if weak and cut:
        log("%d closed path(s) burned with less than half the energy of the cuts: taken as engraved outlines, "
            "not cuts" % len(weak))
    passes = max((L["passes"] for L in cut), default=1)
    if passes > 1:
        log("Cuts burned in up to %d passes (the same path again)" % passes)
    lines = opens + [L["pts"] for L in weak]
    return [L["pts"] for L in cut], lines, raster_spacing(opens)


def raster_spacing(opens):
    """Row spacing of raster engraving (many straight rows at one angle, close together), or None."""
    rows = [p for p in opens if len(p) == 2 and math.hypot(*(p[1] - p[0])) > 0.5]
    if len(rows) < 20:
        return None
    d = np.array([p[1] - p[0] for p in rows])
    ang = np.mod(np.degrees(np.arctan2(d[:, 1], d[:, 0])), 180.0)
    hist, edges = np.histogram(ang, bins=36, range=(0, 180))
    k = int(hist.argmax())
    sel = (ang >= edges[k]) & (ang < edges[k + 1])
    if sel.sum() < 20:
        return None
    th = math.radians(float(np.median(ang[sel])))
    nrm = np.array([-math.sin(th), math.cos(th)])
    mids = np.array([(p[0] + p[1]) / 2 for p, s in zip(rows, sel) if s])
    off = np.unique(np.round(mids @ nrm, 4))
    gaps = np.diff(off)
    gaps = gaps[(gaps > 0.005) & (gaps < 2.0)]
    return float(np.median(gaps)) if len(gaps) else None


def geometry(cut_loops, lines, kerf, spacing, log=lambda s: None):
    """(part, engraving area, cut centrelines) as shapely geometry. part is None when nothing was cut out."""
    from shapely.geometry import LineString, Polygon, box
    from shapely.ops import unary_union
    part = None
    if cut_loops:
        polys = []
        for pts in cut_loops:
            pg = Polygon(pts).buffer(0)
            if pg.area > kerf * kerf:
                polys.append(pg)
        polys.sort(key=lambda g: -g.area)
        inside = None
        for pg in polys:                           # even-odd: a cut inside a cut is a hole, inside that an island
            inside = pg if inside is None else inside.symmetric_difference(pg)
        if inside is not None:
            kerf_band = unary_union([LineString(p).buffer(kerf / 2, quad_segs=8) for p in cut_loops])
            part = inside.difference(kerf_band)
            part = unary_union([g for g in getattr(part, "geoms", [part]) if g.area > kerf * kerf * 4])
            if part.is_empty:
                part = None
    engr = None
    if lines:
        half = max(kerf / 2, 0.01)                 # a zero kerf still leaves a line you can see
        engr = unary_union([LineString(p).buffer(half, quad_segs=4) for p in lines if len(p) > 1])
        if spacing:
            r = max(spacing * 0.6, half)
            log("Raster engraving found: rows %.3f mm apart, gaps between rows closed (%.3f mm)" % (spacing, r))
            engr = engr.buffer(r, quad_segs=4).buffer(-r, quad_segs=4)
        engr = engr.simplify(min(0.02, kerf / 4))
    if part is None and engr is not None and not engr.is_empty:
        x0, y0, x1, y1 = engr.bounds
        part = box(x0 - 2, y0 - 2, x1 + 2, y1 + 2)
        log("Nothing was cut out: the sheet is taken as the engraving's box plus 2 mm (%.1f x %.1f mm)"
            % (x1 - x0 + 4, y1 - y0 + 4))
    if part is not None and engr is not None:
        outside = engr.difference(part).area
        engr = engr.intersection(part)
        if outside > 0.01:
            log("%.1f mm2 of engraving lay outside the cut parts and was left out" % outside)
    return part, engr, cut_loops


def run(job):
    from tostep.core.job import UserError
    from . import __version__, __build_date__, cadout, readers, stepper
    p = job.params or {}
    t0 = time.time()
    job.log("Unslice %s (built %s), LASER mode — WORK IN PROGRESS" % (__version__, __build_date__))
    kerf = float(p.get("kerf") or 0.15)
    thick = float(p.get("thickness") or 3.0)
    depth = float(p.get("engrave_depth") if p.get("engrave_depth") is not None else 0.2)
    rep = machine.Report("laser")
    try:
        lines, where = readers.open_lines(job.src, 0, job.log)
        found = machine.guess(lines)
        warn = machine.mismatch_warning(found, "laser")
        if warn:
            job.log(warn)
            rep.notes.append(warn)
        job.log("Reading the laser moves (%s)" % where)
        lines, _ = readers.open_lines(job.src, 0, job.log)
        tp = machine.parse(lines, "laser", log=job.log,
                           heartbeat=lambda n: job.log("Still working: %d lines read, %.0f s" % (n, time.time() - t0)))
    except readers.ReadError as e:
        raise UserError(str(e))
    burn = (tp.power > 0.005) & ~tp.rapid
    if not burn.any():
        raise UserError("No burning moves found: the laser is never switched on with power (M3/M4/M106 and S above 0)."
                        + (" " + warn if warn else ""))
    job.log("%d moves, %d burning, power up to S%.0f%s" % (len(tp.seg), int(burn.sum()), tp.s_max,
                                                          ", inches converted to mm" if tp.inch else ""))
    job.progress(0.2)
    cut_loops, engr_lines, spacing = classify(tp, kerf, p.get("cuts") or "auto", job.log)
    part, engr, _ = geometry(cut_loops, engr_lines, kerf, spacing, job.log)
    if part is None:
        raise UserError("Nothing to rebuild: no closed cuts and no engraving")
    n_parts = len(getattr(part, "geoms", [part]))
    n_holes = sum(len(g.interiors) for g in getattr(part, "geoms", [part]))
    job.log("Kerf %.3f mm: %d part(s) with %d hole(s), %.1f mm2; %d cut path(s); engraving %.1f mm2"
            % (kerf, n_parts, n_holes, part.area, len(cut_loops), engr.area if engr is not None else 0.0))
    rep.add("Laser: %d part(s), %d hole(s), area %.1f mm2, kerf %.3f mm, %d cut path(s)"
            % (n_parts, n_holes, part.area, kerf, len(cut_loops)))
    if engr is not None and not engr.is_empty:
        rep.add("Engraving: %.1f mm2%s" % (engr.area, ", raster rows %.3f mm apart" % spacing if spacing else ""))
    job.progress(0.35)
    from . import extras_base
    base = extras_base(job)
    from shapely.geometry import LineString
    layers = {"PART": [part], "ENGRAVE": [engr] if engr is not None and not engr.is_empty else [],
              "CUT_PATH": [LineString(c) for c in cut_loops],
              "SCORE": [LineString(q) for q in engr_lines if len(q) > 2][:5000]}
    cadout.write_dxf(base + ".dxf", layers)
    cadout.write_svg(base + ".svg", layers, colours={"PART": "#000", "ENGRAVE": "#c60", "CUT_PATH": "#d00",
                                                     "SCORE": "#06c"},
                     fills={"ENGRAVE": "#f3c89a"})
    rep.files += [os.path.basename(base + ".dxf"), os.path.basename(base + ".svg")]
    job.log("Drawing saved: %s and .svg (layers PART, ENGRAVE, CUT_PATH, SCORE)" % (base + ".dxf"))
    if p.get("no_step"):                          # standalone app or browser page without the STEP engine
        rep.notes.append("No STEP engine here: the DXF and SVG are the result (run inside the Twoo STEP CAD Toolbox "
                         "for a STEP of the sheet part).")
        job.log("No STEP engine here: the drawing is the result. Done in %.1f s" % (time.time() - t0))
        job.progress(1.0)
        return rep
    spec = {"base": {"wkt": part.wkt, "z0": 0.0, "h": thick}, "out": job.out, "stl_out": base + ".stl",
            "route": "laser", "tol": 0.01}
    if engr is not None and not engr.is_empty and depth > 0:
        spec["cuts"] = [{"wkt": engr.wkt, "z0": thick - depth, "h": depth + 0.5, "what": "engraving"}]
    job.log("Building the STEP: the parts %.2f mm thick%s" % (
        thick, ", engraving cut %.2f mm deep" % depth if spec.get("cuts") else ""))
    ok, msg = stepper.convert_machined(spec, log=job.log, progress=lambda f: job.progress(0.4 + 0.6 * f))
    if not ok:
        raise UserError("The STEP could not be built: %s (the DXF and SVG are saved)" % msg)
    f = stepper.LAST_FACTS
    rep.add("STEP: %s" % msg)
    rep.files.insert(0, os.path.basename(job.out))
    if f.get("stl_ok"):
        rep.files.append(os.path.basename(base + ".stl"))
    rep.notes.append("Thickness %.2f mm and engraving depth %.2f mm are your settings; the G-code does not say them."
                     % (thick, depth))
    job.log("Done in %.1f s" % (time.time() - t0))
    job.progress(1.0)
    return rep
