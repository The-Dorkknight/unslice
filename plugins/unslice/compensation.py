# Required Notice: Copyright Matthew Armstrong (https://github.com/The-Dorkknight)
# Licensed under the PolyForm Noncommercial License 1.0.0. No warranty.
"""
compensation — put back the size the designer drew, not the size the slicer printed for.

Slicers can grow or shrink the sliced outline on purpose, to make up for how plastic behaves:
  * PrusaSlicer / SuperSlicer: xy_size_compensation (whole outline, holes shrink when it grows) and
    elefant_foot_compensation (first layer shrunk by this much);
  * OrcaSlicer / Bambu Studio: xy_contour_compensation (outer outlines), xy_hole_compensation (holes;
    positive = bigger) and elefant_foot_compensation;
  * Cura: xy_offset (Horizontal Expansion), xy_offset_layer_0 (Initial Layer Horizontal Expansion) and
    hole_xy_offset (Hole Horizontal Expansion; positive = bigger holes), kept in the ";SETTING_3" blob.
The slicer writes the values it used into the file, so the offsets can be undone exactly. What is returned
is a pair per layer: how far the outer outlines were grown (`outer`) and how far the holes were made bigger
(`hole`); both positive = bigger. `undo(geometry, outer, hole)` applies the opposite.
"""
from __future__ import annotations

import re

LIMIT = 1.0          # mm; anything larger is a mistake in the file, not a compensation


def from_cura(blob):
    """The three horizontal-expansion settings out of Cura's ';SETTING_3' text (JSON-escaped, newlines as \\n)."""
    out = {}
    text = blob.replace("\\\\n", "\n").replace("\\n", "\n")
    for key in ("xy_offset_layer_0", "xy_offset", "hole_xy_offset"):
        m = re.search(r"(?:^|\n|\")\s*%s\s*=\s*(-?[\d.]+)" % key, text)
        if m:
            try:
                out["cura_" + key] = float(m.group(1))
            except ValueError:
                pass
    return out


def offsets(settings):
    """-> (callable layer_is_first -> (outer, hole), description) or (None, '') when the file holds none."""
    s = settings or {}
    outer = hole = first = 0.0
    first_total = None                       # Cura: the first layer's own total, replacing the others
    parts = []
    if "xy_size_compensation" in s:
        outer, hole = s["xy_size_compensation"], -s["xy_size_compensation"]
        parts.append("size %+g" % outer)
    if "xy_contour_compensation" in s:
        outer += s["xy_contour_compensation"]
        parts.append("contour %+g" % s["xy_contour_compensation"])
    if "xy_hole_compensation" in s:
        hole += s["xy_hole_compensation"]
        parts.append("hole %+g" % s["xy_hole_compensation"])
    foot = s.get("elefant_foot_compensation", s.get("elephant_foot_compensation", 0.0))
    if foot:
        first = -abs(foot)                   # the first layer is shrunk by this much
        parts.append("first layer %+g" % first)
    if any(k.startswith("cura_") for k in s):
        x = s.get("cura_xy_offset", 0.0)
        outer, hole = x, -x + s.get("cura_hole_xy_offset", 0.0)
        parts.append("horizontal expansion %+g, holes %+g" % (x, s.get("cura_hole_xy_offset", 0.0)))
        if "cura_xy_offset_layer_0" in s:
            first_total = s["cura_xy_offset_layer_0"]
            parts.append("first layer %+g" % first_total)
    if not any(abs(v) > 1e-9 for v in (outer, hole, first, first_total or 0.0)):
        return None, ""
    if max(abs(outer), abs(hole), abs(first), abs(first_total or 0.0)) > LIMIT:
        return None, ""

    def per_layer(is_first):
        if not is_first:
            return outer, hole
        if first_total is not None:
            return first_total, -first_total + (hole + outer)    # holes: the opposite of the outline, plus any extra
        return outer + first, hole - first
    return per_layer, ", ".join(parts)


def undo(geom, outer, hole):
    """The outline as it was before the slicer grew the outer rings by `outer` and made the holes `hole` bigger."""
    if geom is None or geom.is_empty or (abs(outer) < 1e-9 and abs(hole) < 1e-9):
        return geom
    from shapely.geometry import Polygon
    from shapely.ops import unary_union
    polys = [geom] if geom.geom_type == "Polygon" else list(getattr(geom, "geoms", []))
    out = []
    for p in polys:
        if p.geom_type != "Polygon":
            continue
        ext = Polygon(p.exterior).buffer(-outer, join_style=2, mitre_limit=3.0)
        holes = [Polygon(r).buffer(-hole, join_style=2, mitre_limit=3.0) for r in p.interiors]
        g = ext.difference(unary_union(holes)) if holes else ext
        if not g.is_empty:
            out.append(g)
    if not out:
        return geom                               # shrunk to nothing: leave it alone
    return unary_union(out)
