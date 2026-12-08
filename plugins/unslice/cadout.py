# Required Notice: Copyright Matthew Armstrong (https://github.com/The-Dorkknight)
# Licensed under the PolyForm Noncommercial License 1.0.0. No warranty.
"""
cadout — flat drawings for a CAD program or a laser program: DXF (R12, the version everything reads) and SVG.

    write_dxf(path, layers)   layers = {"PART": [shapely geometry or (k,2) arrays], ...}
    write_svg(path, layers, colours)

Polygons are written as closed polylines (outline and holes), lines as open ones; units are millimetres. Standard
library only; no ezdxf needed.
"""
from __future__ import annotations

import numpy as np


def _loops(g):
    """Every ring or line of a shapely geometry (or a bare (k,2) array) as (points, closed)."""
    if isinstance(g, np.ndarray):
        return [(g, False)]
    t = getattr(g, "geom_type", "")
    if t == "Polygon":
        return [(np.asarray(g.exterior.coords), True)] + [(np.asarray(h.coords), True) for h in g.interiors]
    if t in ("MultiPolygon", "GeometryCollection", "MultiLineString"):
        out = []
        for p in g.geoms:
            out.extend(_loops(p))
        return out
    if t == "LineString":
        return [(np.asarray(g.coords), bool(g.is_ring))]
    if t == "LinearRing":
        return [(np.asarray(g.coords), True)]
    return []


def write_dxf(path, layers):
    out = ["0", "SECTION", "2", "HEADER", "9", "$INSUNITS", "70", "4", "0", "ENDSEC",
           "0", "SECTION", "2", "TABLES", "0", "TABLE", "2", "LAYER", "70", str(len(layers))]
    colours = [7, 1, 5, 3, 2, 6, 4]
    for k, name in enumerate(layers):
        out += ["0", "LAYER", "2", name, "70", "0", "62", str(colours[k % len(colours)]), "6", "CONTINUOUS"]
    out += ["0", "ENDTAB", "0", "ENDSEC", "0", "SECTION", "2", "ENTITIES"]
    for name, geoms in layers.items():
        for g in geoms:
            for pts, closed in _loops(g):
                if closed and len(pts) > 1 and np.allclose(pts[0], pts[-1]):
                    pts = pts[:-1]
                if len(pts) < 2:
                    continue
                out += ["0", "POLYLINE", "8", name, "66", "1", "70", "1" if closed else "0"]
                for x, y in pts[:, :2]:
                    out += ["0", "VERTEX", "8", name, "10", "%.4f" % x, "20", "%.4f" % y, "30", "0.0"]
                out += ["0", "SEQEND", "8", name]
    out += ["0", "ENDSEC", "0", "EOF"]
    with open(path, "w", encoding="ascii", newline="\r\n") as fh:
        fh.write("\n".join(out) + "\n")


def write_svg(path, layers, colours=None, fills=None):
    """One <g> per layer; y is flipped so the drawing looks as it does on the machine (y up)."""
    colours = colours or {}
    fills = fills or {}
    allpts = [pts for gs in layers.values() for g in gs for pts, _c in _loops(g) if len(pts)]
    if not allpts:
        lo, hi = np.zeros(2), np.ones(2)
    else:
        P = np.vstack([p[:, :2] for p in allpts])
        lo, hi = P.min(0) - 2, P.max(0) + 2
    w, h = hi - lo
    body = []
    for name, gs in layers.items():
        col = colours.get(name, "#000")
        fill = fills.get(name, "none")
        body.append('<g id="%s" stroke="%s" fill="%s" fill-rule="evenodd" stroke-width="0.15">' % (name, col, fill))
        for g in gs:
            loops = _loops(g)
            if fill != "none" and getattr(g, "geom_type", "") in ("Polygon", "MultiPolygon"):
                polys = [g] if g.geom_type == "Polygon" else list(g.geoms)
                for pg in polys:
                    d = " ".join(_path(np.asarray(r.coords), True, lo, hi) for r in [pg.exterior, *pg.interiors])
                    body.append('<path d="%s"/>' % d)
                continue
            for pts, closed in loops:
                if len(pts) >= 2:
                    body.append('<path fill="none" d="%s"/>' % _path(pts, closed, lo, hi))
        body.append("</g>")
    svg = ('<?xml version="1.0" encoding="UTF-8"?>\n<svg xmlns="http://www.w3.org/2000/svg" width="%.3fmm" '
           'height="%.3fmm" viewBox="0 0 %.3f %.3f">\n%s\n</svg>\n' % (w, h, w, h, "\n".join(body)))
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(svg)


def _path(pts, closed, lo, hi):
    xs = pts[:, 0] - lo[0]
    ys = hi[1] - pts[:, 1]
    d = "M%.3f %.3f " % (xs[0], ys[0]) + " ".join("L%.3f %.3f" % (a, b) for a, b in zip(xs[1:], ys[1:]))
    return d + (" Z" if closed else "")
